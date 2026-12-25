"""Sessão Spotify opcional e compartilhada, independente de MPRIS."""

from hashlib import sha256
from dataclasses import replace
import json
import time
from urllib.parse import urlencode

from gi.repository import Gio, GLib

from .spotify_credentials import ConnectionConfig, ConnectionFile, REFRESH_LIFETIME, SCOPES, SecretVault, Tokens, client_id
from .spotify_models import ACCOUNTS, API
from .services import Http, Vault
from .spotify_oauth import REDIRECT_URI

STATUS = {
    "loading": "Verificando a conta Spotify…",
    "saving": "Atualizando a conta Spotify…",
    "disconnected": "Web API desconectada.",
    "disconnected_ok": "Conta desconectada neste plugin.",
    "authorizing": "Aguardando a autorização no navegador.",
    "exchanging": "Confirmando a autorização com o Spotify…",
    "connected": "Conta autorizada para a Web API.",
    "needs_refresh": "Conta autorizada. A sessão será renovada na próxima consulta.",
    "refreshing": "Renovando a sessão do Spotify…",
    "invalid_client": "Informe o Client ID de 32 caracteres do Developer Dashboard.",
    "config_failed": "Não foi possível ler ou gravar a configuração de conexão.",
    "vault_failed": "Cofre inacessível. A recuperação será repetida quando a carteira estiver disponível.",
    "vault_empty": "A carteira ainda não devolveu a autorização. Tentando novamente…",
    "vault_invalid": "O registro do cofre não corresponde à configuração desta conexão.",
    "cleanup_failed": "A limpeza do cofre ficou pendente. Desbloqueie o cofre e clique em Desconectar para concluir a limpeza local.",
    "memory_fallback": "Conta autorizada. O cofre não confirmou a gravação e a sessão atual está em memória.",
    "cancelled": "Autorização cancelada.",
    "denied": "A autorização foi recusada no Spotify.",
    "expired": "A autorização expirou. Conecte novamente.",
    "port_busy": "A porta local 8765 está ocupada. Feche o aplicativo que a usa e tente novamente.",
    "loopback_busy": "A porta de retorno local está em uso (10048). Tente conectar novamente para obter outra porta.",
    "loopback_denied": "O Windows negou a abertura da porta de retorno local (10013). Tente novamente.",
    "listener_failed": "Não foi possível iniciar o retorno de autorização em 127.0.0.1. Tente novamente.",
    "browser_failed": "Não foi possível abrir o navegador padrão.",
    "account_mismatch": "A conta no navegador é diferente da conta conectada. A autorização anterior foi mantida.",
    "upgrade_store_failed": "O cofre não confirmou a atualização. A autorização anterior foi mantida.",
    "account_unverified": "O Spotify não confirmou a conta. A autorização anterior foi mantida.",
    "authorization_failed": "O Spotify não concluiu a autorização.",
    "invalid_request": "O Spotify recusou a solicitação. Confira o Client ID e a URI no painel.",
    "unauthorized": "Sessão inválida ou revogada. Conecte novamente.",
    "insufficient_scope": "O Spotify não concedeu todas as permissões solicitadas.",
    "premium": "Spotify Premium necessário.",
    "forbidden": "Acesso insuficiente. Confira as permissões, a conta e o modo de acesso no Spotify.",
    "rate_limited": "O Spotify limitou as solicitações. Tente mais tarde.",
    "quota_exceeded": "A cota da Web API do Spotify foi esgotada. Tente mais tarde.",
    "timeout": "O Spotify demorou a responder.",
    "network": "Rede indisponível para acessar o Spotify.",
    "unavailable": "O serviço do Spotify está temporariamente indisponível.",
    "invalid_response": "A resposta do Spotify foi inválida.",
    "response_limit": "A resposta do Spotify excedeu o limite.",
}


class SpotifySession:
    def __init__(self, http: Http, config=None, vault: Vault | None = None, authorize=None, clock=time.time,
                 monotonic=time.monotonic, *, scheduler=GLib):
        if authorize is None:
            from .spotify_pkce import Authorization
            authorize = Authorization
        self.scheduler = scheduler
        self.http = http
        self.file = config if config is not None else ConnectionFile()
        slot = sha256(str(self.file.path.resolve()).encode()).hexdigest()
        self.vault = vault if vault is not None else SecretVault(slot)
        self.authorize = authorize
        self.clock = clock
        self.monotonic = monotonic
        self.config = ConnectionConfig()
        self.tokens = None
        self.saved = False
        self.restore_timer = None
        self.restore_delay = 2
        self.initialized = False
        self.closed = False
        self.busy = False
        self.state = "disconnected"
        self.pending = None
        self.exchange = None
        self.renewal = None
        self.waiters = []
        self.retry_at = 0.0
        self.refresh_error = ""
        self.rejected_access = None
        self.generation = 0
        self.on_change = lambda: None
        self.on_invalidate = lambda: None
        self.on_session_change = lambda: None

    def status(self):
        state = self.state
        if state == "connected" and self.tokens is not None and self.tokens.expires_at <= self.clock():
            state = "needs_refresh"
        return {"state": state, "message": STATUS[state], "clientId": self.config.client_id,
                "redirectUri": REDIRECT_URI, "scopes": sorted(self.tokens.scopes) if self.tokens else [],
                "storage": "secure" if self.saved else "memory" if self.tokens else
                "available" if self.vault.available else "unavailable",
                "connected": self.tokens is not None, "busy": self.busy or self.renewal is not None,
                "authorizing": self.pending is not None or self.exchange is not None,
                "cleanup": self.config.cleanup and not self.saved}

    def _state(self, state):
        if not self.closed:
            self.state = state
            self.on_change()

    def initialize(self):
        if self.initialized or self.closed:
            return
        self.initialized = self.busy = True
        self._state("loading")
        def configured(ok, config):
            if self.closed:
                return
            if not ok:
                self.busy = False
                if getattr(self.file, "retry_load", False):
                    self._retry_wallet(self._retry_configuration)
                self._state("config_failed")
                return
            self.config = config
            self.vault.detect(detected)

        def detected(_available):
            if self.closed:
                return
            if self.config.restore and not self.config.cleanup:
                self.vault.perform("lookup", None, loaded)
            else:
                self.busy = False
                self._state("cleanup_failed" if self.config.cleanup else "disconnected")

        def loaded(ok, value):
            if self.closed:
                return
            self.busy = False
            if not ok or not value:
                self._retry_wallet(self._restore_again)
                self._state("vault_empty" if ok else "vault_failed")
                return
            try:
                raw = json.loads(value) if value and len(value) <= 32768 else None
                self.tokens = Tokens.from_storage(raw, self.config.client_id)
            except (ValueError, RecursionError):
                self.tokens = None
            self.saved = self.tokens is not None
            if self.saved:
                self._invalidate_requests()
                self._state("connected")
            else:
                self._state("vault_invalid")

        self.file.dispatch(self.file.load, configured)

    def _retry_configuration(self):
        if self.tokens is None and not self.config.client_id:
            self.initialized = False
            self.initialize()

    def _restore_again(self):
        if self.config.restore and self.tokens is None:
            self.initialized = False
            self.initialize()

    def _retry_wallet(self, callback):
        if self.restore_timer is not None:
            self.scheduler.source_remove(self.restore_timer)
        def retry():
            self.restore_timer = None
            if self.busy or self.pending or self.exchange or self.renewal:
                self._retry_wallet(callback)
            elif not self.closed:
                callback()
            return GLib.SOURCE_REMOVE

        self.restore_timer = self.scheduler.timeout_add(self.restore_delay * 1000, retry)
        self.restore_delay = min(60, self.restore_delay * 2)

    def _configure(self, identifier, done, *, restore=False, cleanup=False):
        config = ConnectionConfig(identifier, restore, cleanup)
        self.config = config

        def saved(ok, _value):
            if not self.closed:
                done(ok)
        self.file.dispatch(lambda: self.file.save(config), saved)

    def set_client_id(self, value, after=None):
        if self.busy or self.closed:
            return
        identifier = client_id(value)
        if identifier is None:
            self._state("invalid_client")
            return
        if identifier == self.config.client_id:
            if after is not None:
                after()
            else:
                # Preserve o diagnóstico da sessão atual.
                self.on_change()
            return

        old_secret = self.config.restore or self.config.cleanup
        self.busy = True
        self._invalidate()
        self._state("saving")

        def configured(ok):
            if not ok:
                self.busy = False
                self._state("config_failed")
            elif old_secret:
                self._erase("disconnected", after)
            else:
                self.busy = False
                self._state("disconnected")
                if after is not None:
                    after()

        self._configure(identifier, configured, cleanup=old_secret)

    def connect(self, value, scopes=frozenset(), *, account=None):
        if (self.state in ("vault_failed", "vault_invalid") and self.config.restore
                or self.state == "config_failed" and getattr(self.file, "retry_load", False)):
            self.on_change()
            return
        if self.closed:
            return
        if self.busy or self.pending is not None or self.exchange is not None or self.renewal is not None:
            self.on_change()
            return
        if not isinstance(scopes, frozenset) or not scopes <= SCOPES:
            self._state("invalid_request")
            return
        self.set_client_id(value, lambda: self._begin(scopes, account))

    def _begin(self, scopes, account):
        if self.config.cleanup or self.busy:
            return
        if (self.tokens is not None and scopes <= self.tokens.scopes
                and self.state not in ("unauthorized", "expired")):
            self.on_change()
            return
        identifier = self.config.client_id
        if self.tokens:
            scopes = scopes | self.tokens.scopes

        def returned(error, code, verifier, redirect):
            self.pending = None
            if self.closed:
                return
            if error:
                self._state(error)
                return
            cancel = Gio.Cancellable()
            self.exchange = cancel
            self._state("exchanging")
            form = {"grant_type": "authorization_code", "client_id": identifier,
                    "code": code, "redirect_uri": redirect, "code_verifier": verifier}
            self._token_request(form, cancel, lambda result: received(cancel, result))

        def received(cancel, result):
            if self.exchange is not cancel or self.closed:
                return
            tokens = Tokens.from_response(result.data, self.clock)
            if tokens is None:
                self.exchange = None
                self._state(self._token_error(result.error))
                return
            if self.tokens is not None and not scopes <= tokens.scopes:
                self.exchange = None
                self._state("insufficient_scope")
                return
            if account is not None or getattr(self.file, "verify_profile", False):
                def verified(profile):
                    if self.exchange is not cancel or self.closed:
                        return
                    data = profile.data
                    if profile.error or not isinstance(data, dict) or data.get("type") != "user" or not data.get("account_id"):
                        self.exchange = None
                        self._state("account_unverified")
                    elif account is not None and data["account_id"] != account:
                        self.exchange = None
                        self._state("account_mismatch")
                    elif account is not None and self.saved and self.config.restore and not self.config.cleanup:
                        store_upgrade(tokens)
                    else:
                        accepted(tokens)

                self.http.request("GET", API + "/v1/me", verified, cancel=cancel, access_token=tokens.access)
                return
            accepted(tokens)

        def store_upgrade(tokens):
            self.exchange = None
            self.busy = True
            self._state("saving")

            def stored(ok, written):
                if self.closed:
                    return
                if ok and written:
                    accepted(tokens, persisted=True)
                else:
                    self.busy = False
                    self._state("upgrade_store_failed")

            self.vault.perform("store", tokens.serialize(identifier), stored)

        def accepted(tokens, *, persisted=False):
            self.exchange = None
            # A resposta do Spotify é a fonte dos scopes efetivamente concedidos.
            self.tokens = replace(tokens, scopes=tokens.scopes & scopes)
            self.busy = True
            self._invalidate_requests()
            state = "connected" if scopes <= tokens.scopes else "insufficient_scope"
            if persisted:
                self.busy = False
                self._state(state)
            else:
                self._store(state)

        self.pending = self.authorize(identifier, scopes, returned)
        self._state("authorizing")
        self.pending.start()

    @staticmethod
    def _token_error(error):
        if error == "invalid_grant":
            return "unauthorized"
        return error if error in STATUS else "invalid_response"

    def _token_request(self, fields, cancel, done):
        self.http.request("POST", ACCOUNTS + "/api/token", done, cancel=cancel,
                          body=urlencode(fields).encode("ascii"), form=True)

    def cancel(self):
        if self.pending is not None:
            self.pending.cancel()
        elif self.exchange is not None:
            exchange, self.exchange = self.exchange, None
            exchange.cancel()
            self._state("cancelled")

    def _store(self, state, after=None):
        if not self.vault.available and not self.config.restore and not self.config.cleanup:
            self.saved = self.busy = False
            self._state(state)
            if after is not None:
                after()
            return

        old_secret = self.config.restore or self.config.cleanup

        def finish(persisted, fallback="memory_fallback"):
            self.busy = False
            self.saved = persisted
            self._state(state if persisted else fallback)
            if after is not None:
                after()

        def confirmed(ok):
            if ok:
                finish(True)
            else:
                self._configure(self.config.client_id, lambda _ok: finish(False), cleanup=True)

        def stored(ok, written):
            if self.closed:
                return
            if ok and written:
                self._configure(self.config.client_id, confirmed, restore=True)
            else:
                finish(False)

        def marked(ok):
            if ok:
                self.vault.perform("store", self.tokens.serialize(self.config.client_id), stored)
            elif old_secret:
                # O disco ainda pode autorizar a restauração da sessão anterior.
                self.vault.perform("clear", None, cleared)
            else:
                finish(False)

        def cleared(ok, _removed):
            if not self.closed:
                finish(False, "memory_fallback" if ok else "cleanup_failed")

        self.saved = False
        self._state("saving")
        self._configure(self.config.client_id, marked, cleanup=True)

    def _erase(self, state, after=None):
        self.busy = True
        self._state("saving")

        def detected(_available):
            if not self.closed:
                self.vault.perform("clear", None, cleared)

        def cleared(ok, _removed):
            if self.closed:
                return
            if ok:
                self._configure(self.config.client_id, finished)
            else:
                self.busy = False
                self._state("cleanup_failed")

        def finished(ok):
            self.busy = False
            self._state(state if ok else "config_failed")
            if ok and after is not None:
                after()

        self.vault.detect(detected)

    def disconnect(self, state="disconnected_ok"):
        if self.busy or self.closed:
            return
        old_secret = self.config.restore or self.config.cleanup
        self.busy = True
        self._invalidate()

        def marked(ok):
            if old_secret:
                self._erase(state)
            else:
                self.busy = False
                self._state(state if ok else "config_failed")

        if self.config.client_id:
            self._state("saving")
            self._configure(self.config.client_id, marked, cleanup=old_secret)
        else:
            marked(True)

    def _invalidate_requests(self):
        self.generation += 1
        self.retry_at, self.refresh_error = 0.0, ""
        self.on_invalidate()
        self.on_session_change()

    def _invalidate(self):
        if self.restore_timer is not None:
            self.scheduler.source_remove(self.restore_timer)
            self.restore_timer = None
        self.cancel()
        self.tokens, self.saved, self.rejected_access = None, False, None
        self._invalidate_requests()
        if self.renewal is not None:
            renewal, self.renewal = self.renewal, None
            renewal.cancel()
        self._resolve_waiters("unauthorized")

    def close(self):
        self.closed = True
        self._invalidate()

    def access(self, scopes, callback, rejected=None):
        """Entrega o token somente a um consumidor interno, após a checagem dos scopes."""
        tokens = self.tokens
        if self.closed or tokens is None:
            callback(None, "unauthorized")
        elif not scopes <= tokens.scopes:
            callback(None, "insufficient_scope")
        elif tokens.expires_at > self.clock() + 30 and tokens.access not in (rejected, self.rejected_access):
            callback(tokens.access, "")
        elif self.pending is not None or self.exchange is not None or (self.busy and self.renewal is None):
            callback(None, "busy")
        elif self.monotonic() < self.retry_at:
            callback(None, self.refresh_error)
        elif len(self.waiters) >= 32:
            callback(None, "busy")
        else:
            self.waiters.append((scopes, callback))
            if self.renewal is None:
                self._refresh(tokens)

    def _persist_rotation(self, after=None):
        tokens = self.tokens
        self.busy = True

        def retry():
            if self.tokens is tokens and self.config.restore and not self.config.cleanup:
                self._persist_rotation()

        def stored(ok, written):
            if self.closed:
                return
            self.busy = False
            self.saved = bool(ok and written)
            if self.saved:
                self.restore_delay = 2
            else:
                self._retry_wallet(retry)
            self._state("connected" if self.saved else "memory_fallback")
            if after is not None:
                after()

        self.vault.perform("store", tokens.serialize(self.config.client_id), stored)

    def _refresh(self, tokens):
        cancel = self.renewal = Gio.Cancellable()
        self._state("refreshing")

        def received(result):
            if self.renewal is not cancel or self.closed:
                return
            refreshed = Tokens.from_response(result.data, self.clock, previous=tokens)
            if refreshed is not None:
                self.rejected_access = None
                self.tokens = replace(refreshed, scopes=refreshed.scopes & tokens.scopes)
                self.busy = True
                if self.tokens.scopes != tokens.scopes:
                    self._invalidate_requests()
                def stored():
                    self.renewal = None
                    self._resolve_waiters()
                    self.on_change()
                if self.config.restore and not self.config.cleanup:
                    # A rotação pertence à mesma autorização. Mantenha o marcador
                    # restaurável mesmo se o processo terminar durante a gravação.
                    self._persist_rotation(stored)
                else:
                    self._store("connected", stored)
                return
            self.renewal = None
            error = self._token_error(result.error)
            if result.error == "invalid_grant":
                expired = (tokens.authorized_at is not None
                           and self.clock() - tokens.authorized_at >= REFRESH_LIFETIME)
                self.disconnect("expired" if expired else "unauthorized")
            else:
                default_wait = 60 if error == "quota_exceeded" else 2
                self.retry_at = self.monotonic() + (result.retry_after if result.retry_after is not None else default_wait)
                self.refresh_error = error
                self._state(error)
                self._resolve_waiters(error)

        form = {"grant_type": "refresh_token", "refresh_token": tokens.refresh, "client_id": self.config.client_id}
        self._token_request(form, cancel, received)

    def mark_rejected(self, token):
        if self.tokens is not None and self.tokens.access == token:
            self.rejected_access = token

    def reject(self, token):
        if (self.tokens is not None and self.tokens.access == token and self.renewal is None
                and not self.busy):
            self.mark_rejected(token)
            self.refresh_error = "unauthorized"
            self.retry_at = self.monotonic() + 30
            self._state("unauthorized")

    def _resolve_waiters(self, error=""):
        waiters, self.waiters = self.waiters, []
        for scopes, callback in waiters:
            if error or self.tokens is None:
                callback(None, error or "unauthorized")
            elif scopes <= self.tokens.scopes:
                callback(self.tokens.access, "")
            else:
                callback(None, "insufficient_scope")
