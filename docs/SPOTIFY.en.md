[← Great Spotify](../README.en.md)　·　[Português](SPOTIFY.md)

# Spotify Web API · optional connection

**Without signing into the plugin**, you can play or pause, skip, go back, raise or lower volume, mute, shuffle and repeat. The Wide Key reads your chosen media session via GSMTC on Windows or MPRIS on Linux. Windows volume is experimental and requires Spotify Desktop’s local slider. Check that the output is this computer before adjusting volume. Playback and account restrictions remain with the client.

**With authorization**, you can check and change whether a track is saved, display its status on the Spotify panel and select and start accessible playlists. The plugin does not stream audio.

## Access and limits

The registration steps are for personal, noncommercial use. On the [Personal tier](https://developer.spotify.com/personal/documentation/web-api/concepts/access-tiers), the owner needs Premium and may add up to five other users in **User Management**. Account quotas and rate limits apply. [Playback control](https://developer.spotify.com/personal/documentation/web-api/reference/start-a-users-playback) requires Premium and an eligible device. Apps for a wider audience have separate verification and approval requirements. A personal Client ID does not grant that approval.

## Registration and authorization

1. Sign in to the [Dashboard](https://developer.spotify.com/dashboard) with the intended account. Choose **Create app**. Provide an original name without trademarks, a description and the purpose of the app. If prompted for a product, select **Web API**.
2. Add exactly `http://127.0.0.1:8765/callback` under **Redirect URIs**. Review the terms and save. Use the numeric address with no trailing slash. [Redirect rules](https://developer.spotify.com/personal/documentation/web-api/concepts/redirect_uri)
3. Copy only the **Client ID** from the [app overview](https://developer.spotify.com/personal/documentation/web-api/concepts/apps). In Taurilanzi, configure **Curtir música** or **Playlists**, expand **Conta Spotify** and paste it into **Client ID**. OAuth PKCE requires no Client Secret.
4. Click **Conectar conta Spotify**. In a browser on the same computer, check the account and the six scopes below. Authorize and return to the editor within three minutes. Never share the callback URL with its parameters.
5. On Windows, play a regular track on this computer in Spotify Desktop using the same account. Check the active Spotify Connect device under **Conta Spotify** and choose **Confirmar este computador** only if it matches. The plugin checks the local track and device again before a library change or playlist start. A new device ID may require confirmation again.
6. Enable **Permitir curtir e descurtir músicas nesta conta** to change the library. Assigning likes to rotation on Windows requires separate consent in the movement settings. Pick an item in **Minhas playlists** or use a playlist link or URI. Check **Reprodução**. On Linux, select a device manually if the destination is ambiguous.
7. Reopen the plugin and check that the account is still connected. If the session is temporary, unlock the keyring and reconnect. The plugin attempts to restore saved sessions on startup.

**Why is the port different?** Keep `http://127.0.0.1:8765/callback` in the Dashboard on both systems. Windows requests a free port for each attempt using [PKCE on loopback](https://developer.spotify.com/personal/documentation/web-api/concepts/redirect_uri). Linux uses the registered port. Keep the numeric IP and path exactly as shown.

## Permissions requested together

- `user-library-read` + `user-library-modify` — check, save and remove tracks.
- `playlist-read-private` + `playlist-read-collaborative` — list accessible private and collaborative playlists.
- `user-read-playback-state` + `user-modify-playback-state` — read devices and playback state, start or adjust playback.

[Official scopes](https://developer.spotify.com/personal/documentation/web-api/concepts/scopes) · A permission does not guarantee access to catalog results, tracks or counts for another user’s playlist.

## Privacy and disconnection

The plugin reads local state and metadata through the Windows media session or Linux D-Bus and may fetch covers from addresses supplied by the player. The optional connection sends requests directly to Spotify for authorization, account identification, library access, device selection and requested commands. The plugin has no telemetry and never receives your password. Your browser manages Spotify cookies. See [Spotify’s privacy policy](https://www.spotify.com/legal/privacy-policy/).

The Client ID, preferences and consent markers stay on the computer. Windows uses per-user DPAPI for persistent tokens. Linux uses Secret Service, including compatible KWallet setups. A temporary session keeps tokens in memory. The plugin can remember the last track and position for up to 32 account-linked contexts. Entries are used for up to seven days and cleanup is requested on disconnect. Settings and exports may identify selected content. Review them before sharing.

Clear the checkbox to withdraw permission to like tracks. To end the session, choose **Conta Spotify → Desconectar conta**. If deletion fails, unlock the keyring and confirm cleanup. Also revoke access under [Account apps](https://www.spotify.com/account/apps/). Review saved key references and exported copies separately.

## Troubleshooting

- **Invalid redirect or busy port** — compare the full URI, wait for the previous attempt to expire and retry on the same computer.
- **401 / 403** — check the session, scopes, Premium, user list and content access. Reconnect if authorization expired.
- **429 or exhausted quota** — wait for the service’s retry window. Avoid repeated presses.
- **No device** — open the client, check Spotify Connect and select an available, unrestricted destination.
- **10048 or 10013 on Windows** — a port was in use or access was denied. Cancel the attempt, start again and use only the new browser tab. Keep the registered URI and firewall unchanged.
- **Like blocked on Windows** — check consent, active computer and current track. Wait for the local and connected playback states to agree. Record only the inspector’s message if the issue persists.
