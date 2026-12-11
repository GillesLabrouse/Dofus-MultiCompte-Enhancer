# Dofus MultiCompte Enhancer

[![Windows CI and Release](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/actions/workflows/windows-build.yml/badge.svg)](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/actions/workflows/windows-build.yml)
[![Latest release](https://img.shields.io/github/v/release/silverspy/Dofus-MultiCompte-Enhancer?display_name=tag)](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/releases/latest)

[Français](#français) · [English](#english)

<p align="center">
  <img src="docs/images/dofus-integration.jpg" width="820" alt="Dofus MultiCompte Enhancer intégré à l'interface de Dofus" />
</p>

## Français

Dofus MultiCompte Enhancer est une application Windows pour jouer avec plusieurs comptes Dofus. Elle permet de former un groupe, de changer de personnage et de reproduire un clic dans les autres fenêtres du jeu.

### Lancer Dofus et former le groupe

Sélectionnez vos comptes dans le launcher Ankama, puis appuyez sur Play, le triangle vert dans l’application. Si les deux launchers sont installés, Play utilise Ankama Launcher 2, même si l’ancien est déjà ouvert. Si vous avez uniquement l’ancien, Play lance Dofus avec celui-ci.

Les deux launchers peuvent se bloquer au démarrage. Si l’ancien reste ouvert dans la zone de notification Windows, quittez-le depuis son icône. Confirmez la fermeture si le launcher vous le demande, puis appuyez à nouveau sur Play.

Si vos personnages sont déjà en jeu, Play commence par les invitations. L’application identifie chaque personnage par le titre de sa fenêtre. Le meneur invite les autres personnages et l’application accepte chaque invitation dans la fenêtre du destinataire. Elle vérifie que tous ont rejoint le groupe avant de revenir au meneur. Un sablier sur un portrait indique une invitation encore en attente.

Pour repérer le bouton sans cliquer dessus, lancez `python app/ankama_launcher.py --dry-run --timeout 20` depuis la racine du dépôt. Ajoutez `--diagnostic play-check.png` pour enregistrer une capture avec le point détecté. Sur Ankama Launcher 2, le bouton vert `JOUER` se trouve au-dessus de `Dofus 3.0`, à gauche de `Compte principal`. Sur l’ancien launcher, l’application repère le bouton Play blanc et l’icône des comptes.

### Répliquer les clics et changer de fenêtre

Appuyez sur votre raccourci de réplication pour reproduire les clics, le défilement à la molette et les frappes clavier dans les autres fenêtres. L’application place le pointeur au même endroit dans chaque fenêtre, en tenant compte de sa taille. Elle laisse au jeu le temps de détecter le survol, l’appui et le relâchement. Gardez la souris immobile jusqu’au retour à la fenêtre de départ. Le même raccourci désactive la réplication.

Dans les paramètres, choisissez la `Vitesse des clics` en fonction de la fenêtre Dofus la plus lente, puis enregistrez. Survolez le bouton `i` à côté du réglage pour savoir quel profil choisir. Les délais ci-dessous correspondent aux pauses entre les clics de souris sur deux fenêtres successives.

- `Rapide (60 FPS)` prévoit environ 75 ms entre les clics.
- `Équilibré (30 FPS)` prévoit environ 120 ms.
- `Stable (15 FPS)`, le réglage par défaut, conserve les 210 ms de la v0.7.0. Choisissez-le si un personnage manque des clics sur les objets.

Pour passer au personnage précédent ou suivant, attribuez une touche, un bouton de souris ou un sens de défilement à chaque raccourci. L’application met le personnage sélectionné en surbrillance avant d’afficher sa fenêtre.

### Utiliser `/travel` avec le meneur

Dans les paramètres, `Auto execute fast travel` est activé par défaut. Pour le désactiver, décochez la case et enregistrez. Après réactivation, copiez une nouvelle commande pour lancer le trajet.

Avec l’application ouverte, copiez une commande complète, par exemple `/travel 21,66` ou `/travel -2,-18`. L’application vérifie que le champ de discussion du meneur est vide avant d’y envoyer la commande. Si vous avez commencé un message, le brouillon reste intact. Si le champ est illisible, l’application ignore la commande. Pour réessayer, copiez-la à nouveau une fois le champ vide.

### Paramètres de l’application

La couronne désigne le meneur. Les icônes indiquent les classes et la surbrillance signale la fenêtre active. Dans les paramètres, vous pouvez modifier l’orientation, la taille et la transparence de l’application, régler les raccourcis et choisir le français ou l’anglais. Vous pouvez aussi verrouiller la position de l’application ou l’ordre des personnages.

Pour réduire l’application, ouvrez les paramètres. Un clic droit sur son icône dans la zone de notification Windows permet de la réafficher ou de la quitter.

<p align="center">
  <img src="docs/images/toolbar-vertical.png" height="390" alt="Application en disposition verticale avec le meneur et le personnage actif" />
  &nbsp;&nbsp;&nbsp;
  <img src="docs/images/settings-window.png" height="390" alt="Fenêtre des paramètres de Dofus MultiCompte Enhancer" />
</p>

### Télécharger la version Windows

Les deux éditions incluent Python. Téléchargez celle qui vous convient depuis la [dernière version publiée](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/releases/latest).

| Fichier | Utilisation |
|---|---|
| `Dofus-MultiCompte-Enhancer-Setup.exe` | L’installateur est recommandé pour un usage courant. Il crée les raccourcis du Bureau et du menu Démarrer, et permet de désinstaller l’application depuis Windows. |
| `Dofus-MultiCompte-Enhancer-Portable.exe` | Placez le fichier dans le dossier de votre choix et ouvrez-le directement. |

L’édition installée sépare Python des fichiers de l’application. L’édition portable regroupe tout dans un seul exécutable avec PyInstaller, un format plus susceptible de déclencher une fausse alerte de Microsoft Defender. Windows peut aussi afficher un avertissement SmartScreen pour un téléchargement non signé.

L’application vérifie au démarrage si une mise à jour est disponible. Choisissez « Mettre à jour » pour l’installer ou « Plus tard » pour continuer à jouer. Les deux éditions enregistrent vos réglages et vos personnages dans le même dossier.

```text
%LOCALAPPDATA%\Dofus MultiCompte Enhancer
```

### Développement et publication

Utilisez Windows et Python 3.12. Exécutez ces commandes depuis la racine du dépôt.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m PyInstaller --noconfirm --clean Dofus-MultiCompte-Enhancer.spec
python -m PyInstaller --noconfirm --clean --distpath dist-installed --workpath build-installed Dofus-MultiCompte-Enhancer-Onedir.spec
```

L’exécutable portable se trouve dans `dist\Dofus-MultiCompte-Enhancer.exe`. La dernière commande PyInstaller produit une distribution en dossier. Pour préparer l’installateur, remplacez cette dernière commande par `.\scripts\Build-InstalledRuntime.ps1`. Ce script copie l’application dans `dist-installed\app` et Python dans `dist-installed\runtime`.

Quand vous poussez un tag `v*`, GitHub Actions exécute les tests, construit l’installateur avec Inno Setup et publie les deux éditions. Si Microsoft Defender est disponible, il analyse l’exécutable portable et l’exécutable Python de l’édition installée. GitHub fournit une empreinte SHA-256 et une attestation de provenance pour chaque fichier publié.

#### Signer les exécutables

Pour activer la signature Authenticode, encodez le certificat PFX en base64 et placez-le dans le secret GitHub Actions `WINDOWS_CERTIFICATE_BASE64`. Renseignez son mot de passe dans `WINDOWS_CERTIFICATE_PASSWORD`. GitHub Actions signe et horodate l’exécutable portable, l’installateur et le désinstalleur en SHA-256. Sans ces secrets, il publie les exécutables sans signature.

Pour tester la signature en local, générez un certificat autosigné.

```powershell
.\scripts\New-DevelopmentCodeSigningCertificate.ps1
```

Le script écrit le PFX dans le dossier `certificates`, que Git ignore. Gardez ce fichier privé. Windows peut toujours afficher un avertissement SmartScreen avec ce certificat de test.

---

## English

Dofus MultiCompte Enhancer is a Windows application for playing several Dofus accounts at once. Use it to form a group, switch characters and repeat a click across your game windows.

### Launch your team and form a group

Select your accounts in Ankama Launcher, then press Play, the green triangle in the application. If you have both launchers, Play uses Ankama Launcher 2, even when the original launcher is already open. If you have only the original launcher, Play starts Dofus with it.

When switching to Launcher 2, the application asks the original launcher to quit. If the launcher stays in the notification area, use its tray menu to quit. Confirm the exit if prompted, then press Play again.

If your characters are already in the game, Play starts with group invitations. The application reads each character's name from its window title. The leader invites the other characters. The application accepts each invitation in the recipient's window and checks group membership before returning to the leader's window. An hourglass on a portrait means that character's invitation is still pending.

To find the button without clicking it, run `python app/ankama_launcher.py --dry-run --timeout 20` from the repository root. Add `--diagnostic play-check.png` to mark the detected point on a screenshot. On Launcher 2's French Dofus page, the green `JOUER` button sits above `Dofus 3.0` and left of `Compte principal`. The original launcher has a white Play button and an account icon.

### Mirror clicks and switch windows

Press your replication shortcut to mirror mouse clicks, scrolling and keystrokes. For each click, the application moves the pointer to the same relative position in each window. It pauses for the game to register the hover, press and release. Keep the pointer steady until focus returns to the original window. Press the shortcut again to control one character at a time.

In Settings, choose a `Click speed` that suits your slowest Dofus window, then save. Hover over the `i` beside the setting for help choosing a profile. The intervals below are the pauses between mouse clicks on successive windows.

- `Fast (60 FPS)` allows about 75 ms between clicks.
- `Balanced (30 FPS)` allows about 120 ms.
- `Stable (15 FPS)`, the default, keeps the 210 ms interval from v0.7.0. Choose it if a character misses clicks on objects.

Assign a key, mouse button or wheel direction to switch to the previous or next character. The application highlights the selected character before bringing its window forward.

### Travel with the group leader

In Settings, `Auto execute fast travel` is on by default. To turn it off, clear the checkbox and save. When you turn it back on, copy a fresh command to travel.

Copy a complete command such as `/travel 21,66` or `/travel -2,-18` while the application is running. The application sends the command in the configured leader's window after checking that the chat field is empty. It skips the command if the field contains a draft or cannot be read. Copy the command again when the field is empty to retry.

### Application settings

The crown marks the group leader. Each icon shows the character's class, and the highlight shows which window is active. In Settings, you can change the application's orientation, size and opacity, assign shortcuts, and choose French or English. You can also lock the application's position or the order of the characters.

To minimize the application, open Settings. To show it again or quit, right-click its icon in the Windows notification area.

<p align="center">
  <img src="docs/images/toolbar-vertical.png" height="390" alt="Application in vertical layout showing the group leader and active character" />
  &nbsp;&nbsp;&nbsp;
  <img src="docs/images/settings-window.png" height="390" alt="Dofus MultiCompte Enhancer settings" />
</p>

### Download for Windows

Both editions include Python. Download the package you prefer from the [latest release](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/releases/latest).

| File | When to use it |
|---|---|
| `Dofus-MultiCompte-Enhancer-Setup.exe` | Choose the installer for everyday use. It creates Desktop and Start menu shortcuts. You can uninstall the application through Windows. |
| `Dofus-MultiCompte-Enhancer-Portable.exe` | Place the file in the folder of your choice and run it directly. |

The installed edition keeps Python separate from the application files. The portable edition uses PyInstaller to bundle everything into one executable, which is more likely to trigger a false alert from Microsoft Defender. Windows may also show a SmartScreen warning for an unsigned download.

The application checks for updates at startup. Choose `Update now` to install a release or `Later` to keep playing. Both editions save your settings and character list in the same folder.

```text
%LOCALAPPDATA%\Dofus MultiCompte Enhancer
```

### Development and releases

Use Windows and Python 3.12 for a release build. Run the following commands from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m PyInstaller --noconfirm --clean Dofus-MultiCompte-Enhancer.spec
python -m PyInstaller --noconfirm --clean --distpath dist-installed --workpath build-installed Dofus-MultiCompte-Enhancer-Onedir.spec
```

The portable build writes `dist\Dofus-MultiCompte-Enhancer.exe`. The last PyInstaller command builds the optional folder distribution. To prepare the installer, skip that last command and run `.\scripts\Build-InstalledRuntime.ps1`. The script copies the application to `dist-installed\app` and Python to `dist-installed\runtime`.

When you push a `v*` tag, GitHub Actions runs the tests, builds the installer with Inno Setup and publishes both editions. When available, Microsoft Defender scans the portable executable and the installed edition's Python executable. GitHub provides a SHA-256 digest and a build provenance attestation for each package.

#### Sign Windows packages

For Authenticode signing, encode the PFX certificate in base64 and store it in the GitHub Actions secret `WINDOWS_CERTIFICATE_BASE64`. Store the password in `WINDOWS_CERTIFICATE_PASSWORD`. The workflow signs and timestamps the portable executable, installer and uninstaller using SHA-256. Without these secrets, the workflow publishes unsigned packages.

To test signing locally, generate a self-signed certificate.

```powershell
.\scripts\New-DevelopmentCodeSigningCertificate.ps1
```

The script writes the PFX to the Git-ignored `certificates` directory. Keep it private. A self-signed certificate does not establish public SmartScreen trust.

## Avertissement / Disclaimer

Projet communautaire non affilié à Ankama. L'utilisateur reste responsable du respect des conditions d'utilisation du jeu.

This is an unofficial community project and is not affiliated with Ankama. Users remain responsible for complying with the game's terms of service.
