[← Great Spotify](../README.en.md) · [Português](ATUALIZAR.md)

# Update and recover your installation

First, back up your profile and keep the old ZIP and checksum. Export key settings as JSON if you want to compare them. A key export covers only part of your profile. Stay in the same operating system account and **keep Spotify connected while updating**.

Check the source, operating system, SHA-256 and version of the new ZIP. The importer expects a different version. Close the Property Inspector and let the host finish importing without interruption.

## Windows · from a Preview to 1.0.1

1. In the Taurilanzi manager, choose **Great Spotify → Remove → Remove the plugin?**. Remove just this plugin. **Restart** starts it again.
2. Wait for the entry to disappear. Check in Task Manager that `GreatSpotify.exe` has exited.
3. [Import the whole Windows 1.0.1 ZIP](INSTALL-WINDOWS.md). Wait for **Running**. Check an existing key, your dial mappings and **Conta Spotify**.

Taurilanzi for Windows 2026.1223.2019 tries to delete installed files before stopping the old process. Windows prevents removal of the running executable or loaded DLLs. Error 5 can occur after other files have already been deleted. This is why removing the Preview once is important.

## Windows · from the 1.1.0 candidate to 1.0.1 and future updates

**If the installed package already uses `launch.py`, import 1.0.1 directly.** The number now matches Linux. The [importer](https://github.com/fstechlabs/taurilanzi/blob/9cb107381f91101a743a1bc6e12c9a5fdd5440af/src-tauri/src/plugins/install.rs) accepts the change and the [Taurilanzi 2026.1223.2019 service](https://github.com/fstechlabs/taurilanzi/blob/9cb107381f91101a743a1bc6e12c9a5fdd5440af/src-tauri/src/plugins/service.rs) checks the folder and version for equality. A lower version also triggers a reload. Reimporting the same version in the same folder can leave the plugin stopped. If you already run 1.0.1, skip reinstallation. For Previews or an unknown package format, follow the removal steps above.

The host starts the plugin with its built-in Python. The executable and DLLs run from a local copy identified by its contents, outside the folder the importer replaces. The launcher checks the copy, prepares a new one when needed and attempts to remove older versions. Account data is separate.

To switch between packages in this format, open **Plugins → Install plugin → Install by hand → Install from a file…** and select the new ZIP. Confirm the replacement, wait for the new version to show **Running** and check your bindings. Interrupting the host during replacement can leave files missing.

**Lab evidence.** On Taurilanzi for Windows 2026.1223.2019 with virtual D200X and D200 devices, importing directly over Preview 5 reproduced error 5. After migration, the manager replaced 1.1.0 with a different test version and returned to 1.1.0 without removal. All 16 assignments, their settings and a DPAPI file with synthetic data were preserved. This test used no personal Spotify authorization. Other host versions may behave differently.

Allow space for the installed package and up to two local runtime copies during replacement.

### Error 5 or interrupted import

1. Stop retrying the import. Quit Taurilanzi completely, including the tray icon, and wait for the plugin to exit.
2. Reopen Taurilanzi. If the incomplete entry is still listed, remove only Great Spotify through the manager and wait for it to stop. If the entry is gone, proceed with a clean install.
3. Import the verified ZIP. If the issue persists, preserve your profile, application data and the error message. Stay signed in. Avoid deleting folders or changing permissions.
4. To return to a Preview, remove the current version through the manager and import the previous Windows ZIP. Older versions may ignore newer settings.

## Linux

Use the [same installation menu](INSTALL.md) with the new ZIP and confirm replacement. Keep Secret Service accessible. Wait for the new version before reopening the catalog. To roll back, import the previous Linux ZIP with a different version. If the host rejects the upgrade, preserve the installation and note the message.

## After the update

- Check the version in the manager and test an existing binding.
- Open the inspector and confirm image settings and any D200X dial movements.
- Check **Conta Spotify**. If the device ID changed, confirm the correct computer again. Refresh authorization only if the inspector reports missing permissions. See the [account guide](SPOTIFY.en.md).
- If something changed unexpectedly, keep the profile backup and both installers. Record the model and versions without private data.
