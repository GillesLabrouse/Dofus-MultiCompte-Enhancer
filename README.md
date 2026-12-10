# Dofus MultiCompte Enhancer

[![Windows CI and Release](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/actions/workflows/windows-build.yml/badge.svg)](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/actions/workflows/windows-build.yml)
[![Latest release](https://img.shields.io/github/v/release/silverspy/Dofus-MultiCompte-Enhancer?display_name=tag)](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/releases/latest)

[Français](#français) · [English](#english)

<p align="center">
  <img src="docs/images/dofus-integration.jpg" width="820" alt="Dofus MultiCompte Enhancer intégré à l'interface de Dofus" />
</p>

## Français

Pilotez vos comptes Dofus depuis une seule barre compacte, pensée pour rester discrète à côté de l'interface du jeu. **Dofus MultiCompte Enhancer** automatise les manipulations répétitives et vous laisse vous concentrer sur votre partie : lancez votre équipe, formez votre groupe, changez de personnage et répliquez vos actions sans jongler manuellement entre vos fenêtres.

### Trois fonctions pour gagner du temps à chaque session

#### 🚀 1. Auto-connect et invitations automatiques

Appuyez sur Play et laissez l'outil préparer votre session. Il ouvre Ankama Launcher si nécessaire, détecte automatiquement le nombre de comptes sélectionnés et identifie vos personnages à partir des titres de leurs fenêtres en jeu. Votre chef invite ensuite automatiquement tous les autres personnages, chaque invitation est acceptée où que son panneau apparaisse et vous revenez directement sur la fenêtre du chef.

#### 🪞 2. Répliquez vos actions sur toutes les fenêtres

Activez le mode réplication avec le raccourci de votre choix. Vos clics, leur position proportionnelle, les boutons de souris, la molette et vos frappes clavier sont immédiatement reproduits sur les autres clients. Appuyez de nouveau sur le raccourci pour reprendre un contrôle individuel.

#### ⚡ 3. Changez de fenêtre avec un retour visuel instantané

Passez au personnage précédent ou suivant avec une touche clavier, un bouton de souris ou la molette. La barre met d'abord en évidence le personnage sélectionné, puis affiche sa fenêtre : vous voyez immédiatement où vous allez, sans hésitation ni recherche dans la barre des tâches.

### Une interface faite pour rester à portée de main

| | Vous pouvez… |
|:--:|---|
| 👑 | **Repérer immédiatement votre chef et votre fenêtre active** grâce à la couronne, aux icônes de classe et à la surbrillance instantanée. |
| ↔️ | **Choisir une barre verticale ou horizontale** selon la place disponible autour de votre interface Dofus. |
| 🎨 | **Ajuster l'échelle et la transparence** pour garder l'outil visible sans masquer votre jeu. |
| 🔒 | **Verrouiller la barre ou les icônes** afin d'éviter les déplacements involontaires en pleine partie. |
| 🎛️ | **Configurer chaque raccourci** avec votre clavier, vos boutons de souris ou votre molette. |
| 🌍 | **Utiliser l'application en français ou en anglais** depuis le menu des paramètres. |
| 🔄 | **Être averti des nouvelles versions et les installer automatiquement** sans rechercher ni remplacer manuellement l'exécutable. |
| 🖥️ | **Réduire, restaurer ou quitter clairement l'application** depuis les paramètres ou par clic droit sur son icône dans la zone de notification Windows. |

<p align="center">
  <img src="docs/images/toolbar-vertical.png" height="390" alt="Barre verticale avec chef de groupe et personnage actif" />
  &nbsp;&nbsp;&nbsp;
  <img src="docs/images/settings-window.png" height="390" alt="Fenêtre des paramètres de Dofus MultiCompte Enhancer" />
</p>

### Télécharger : portable ou installateur

Choisissez votre format depuis la [dernière Release](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/releases/latest) :

| Version | Pour quel usage ? |
|---|---|
| **`Dofus-MultiCompte-Enhancer-Setup.exe` — recommandé** | Installation Windows classique optimisée pour un démarrage rapide, avec raccourcis dans le menu Démarrer et sur le Bureau, mises à jour intégrées et désinstalleur propre. Cette édition utilise le runtime Python officiel et des fichiers applicatifs séparés afin de réduire au maximum les faux positifs et les mises en quarantaine par Microsoft Defender. |
| **`Dofus-MultiCompte-Enhancer-Portable.exe`** | Aucun installateur : placez cet exécutable où vous le souhaitez et lancez-le directement. Ce fichier autonome repose sur PyInstaller ; son format fortement empaqueté est plus susceptible de déclencher une détection heuristique erronée de l'antivirus. |

**Pour une utilisation normale, choisissez l'installateur.** Cette recommandation vise principalement à éviter que Windows Defender considère à tort l'application comme malveillante et place ses fichiers en quarantaine ; elle ne concerne pas seulement l'avertissement SmartScreen. Aucun format non signé ne peut garantir l'absence totale de faux positif, mais l'édition installée retire la principale source des détections rencontrées avec l'exécutable portable.

Aucune installation séparée de Python n'est nécessaire. Chaque build est testé et analysé par Microsoft Defender avant sa publication. GitHub calcule également l'empreinte SHA-256 des fichiers et fournit une attestation de provenance avec la Release. L'application ne possède actuellement pas de signature Authenticode publiquement reconnue : Windows peut donc encore afficher un avertissement SmartScreen distinct d'une détection antivirus.

Les réglages et les personnages détectés sont enregistrés dans :

```text
%LOCALAPPDATA%\Dofus MultiCompte Enhancer
```

### Développement et publication

Prérequis : Windows et Python 3.12 ou plus récent.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m PyInstaller --noconfirm --clean Dofus-MultiCompte-Enhancer.spec
python -m PyInstaller --noconfirm --clean --distpath dist-installed --workpath build-installed Dofus-MultiCompte-Enhancer-Onedir.spec
```

L'EXE portable est généré dans `dist\Dofus-MultiCompte-Enhancer.exe`. L'arborescence rapide utilisée par l'installateur est générée dans `dist-installed\Dofus-MultiCompte-Enhancer`. La pipeline Windows construit et publie automatiquement les deux distributions lors de l'envoi d'un tag `v*`.

#### Signature Windows hors Store

La pipeline accepte un certificat Authenticode OV, EV ou Microsoft Artifact Signing exporté au format PFX. Configurez les secrets GitHub Actions `WINDOWS_CERTIFICATE_BASE64` et `WINDOWS_CERTIFICATE_PASSWORD` : l'EXE, l'installateur et le désinstalleur seront signés en SHA-256 et horodatés. Sans ces secrets, le build reste disponible mais non signé.

Pour tester localement le processus avec un certificat auto-signé :

```powershell
.\scripts\New-DevelopmentCodeSigningCertificate.ps1
```

Le PFX est créé dans le dossier ignoré `certificates`. Ce certificat de développement ne donne aucune confiance publique à SmartScreen et ne doit jamais être publié.

---

## English

Control your Dofus accounts from one compact toolbar designed to sit discreetly beside the game interface. **Dofus MultiCompte Enhancer** handles repetitive setup so you can focus on playing: launch your team, build the group, switch characters, and mirror actions without manually juggling your windows.

### Toolbar features

#### 🚀 1. Auto-connect and automatic invitations

Press Play to use the accounts selected in Ankama Launcher. If both launchers are installed, the toolbar prefers Ankama Launcher 2, even when the original launcher is already open. On the French Dofus 3.0 page, it looks for the green `JOUER` button above the game selector and to the left of the account selector. The original launcher uses its white Play button and account icon.

The two launchers can block each other at startup. When switching to Launcher 2, Play asks the original launcher to quit and waits for it to exit. If it stays in the notification area or asks you to confirm because a game is running, finish that step in the launcher and press Play again.

When your characters are already in the game, Play starts with group invitations. The toolbar identifies characters by their window titles, accepts invitations from the group leader, and checks membership before returning to the leader's window. An hourglass on a portrait means the invitation is still pending.

To check the selected launcher and button without starting Dofus, run `python app/ankama_launcher.py --dry-run --timeout 20`. Add `--diagnostic play-check.png` to save a screenshot with the detected point marked.

#### 🪞 2. Mirror your actions across every window

Enable replication with your chosen shortcut. The toolbar mirrors clicks, scrolling, and keyboard input across your clients. For a click, it moves the pointer to the corresponding position in each window and gives the game time to register the hover, press, and release. Keep the pointer steady until focus returns to the original window. Press the shortcut again to return to individual control.

#### ⚡ 3. Switch windows with instant visual feedback

Move to the previous or next character with a keyboard key, mouse button, or the wheel. The toolbar highlights your selection before bringing its window forward, so you always know where you are going without searching through the Windows taskbar.

#### 4. Travel with the group leader

With the toolbar running, copy a complete command such as `/travel 21,66` or `/travel -2,-18`. The toolbar finds the configured leader's Dofus window and submits the command if its chat input is empty. If a draft is present or the input cannot be verified, the toolbar skips the command. Copy it again when the field is empty to retry.

### An interface that stays within reach

| | You can… |
|:--:|---|
| 👑 | **Spot your leader and active window instantly** through the crown, class icons, and immediate highlighting. |
| ↔️ | **Choose a vertical or horizontal toolbar** to fit the available space around your Dofus interface. |
| 🎨 | **Adjust scale and opacity** to keep the tool visible without covering the game. |
| 🔒 | **Lock the toolbar or character icons** to prevent accidental movement while playing. |
| 🎛️ | **Configure every shortcut** using your keyboard, mouse buttons, or wheel. |
| 🌍 | **Use the application in French or English** from the settings panel. |
| 🔄 | **Get notified about new releases and install them automatically** without manually finding or replacing the executable. |
| 🖥️ | **Minimize, restore, or clearly quit the application** from Settings or by right-clicking its Windows notification-area icon. |

### Download: portable or installer

Choose a package from the [latest Release](https://github.com/silverspy/Dofus-MultiCompte-Enhancer/releases/latest):

| Package | Best for |
|---|---|
| **`Dofus-MultiCompte-Enhancer-Setup.exe` — recommended** | A standard per-user Windows installation optimized for fast startup, with Start Menu and Desktop shortcuts, integrated updates, and a clean uninstaller. This edition uses the official Python runtime and separate application files to minimize false positives and quarantines by Microsoft Defender. |
| **`Dofus-MultiCompte-Enhancer-Portable.exe`** | No installer: place this executable anywhere and run it directly. This standalone file uses PyInstaller; its heavily bundled format is more likely to trigger an incorrect heuristic antivirus detection. |

**Choose the installer for normal use.** This recommendation primarily aims to prevent Windows Defender from incorrectly classifying the application as malicious and quarantining its files; it is not merely about the SmartScreen warning. No unsigned distribution can guarantee that a false positive will never occur, but the installed edition removes the main source of the detections encountered with the portable executable.

No separate Python installation is required. Every build is tested and scanned with Microsoft Defender before release. GitHub also computes the files' SHA-256 digests and provides a provenance attestation with the Release. The application does not currently have a publicly trusted Authenticode signature, so Windows may still show a SmartScreen warning, which is separate from an antivirus detection.

Settings and detected characters are stored in:

```text
%LOCALAPPDATA%\Dofus MultiCompte Enhancer
```

### Development and releases

Requirements: Windows and Python 3.12 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m PyInstaller --noconfirm --clean Dofus-MultiCompte-Enhancer.spec
python -m PyInstaller --noconfirm --clean --distpath dist-installed --workpath build-installed Dofus-MultiCompte-Enhancer-Onedir.spec
```

The portable EXE is generated at `dist\Dofus-MultiCompte-Enhancer.exe`. The fast application tree used by the installer is generated at `dist-installed\Dofus-MultiCompte-Enhancer`. The Windows pipeline builds and publishes both distributions automatically when a `v*` tag is pushed.

#### Windows signing for non-Store distribution

The pipeline accepts an OV, EV, or Microsoft Artifact Signing Authenticode certificate exported as a PFX. Configure the GitHub Actions secrets `WINDOWS_CERTIFICATE_BASE64` and `WINDOWS_CERTIFICATE_PASSWORD`; the application EXE, installer, and uninstaller are then SHA-256 signed and timestamped. Builds remain available but unsigned when those secrets are absent.

For a local signing-flow test with a self-signed certificate:

```powershell
.\scripts\New-DevelopmentCodeSigningCertificate.ps1
```

The PFX is created in the ignored `certificates` directory. This development certificate provides no public SmartScreen trust and must never be published.

## Avertissement / Disclaimer

Projet communautaire non affilié à Ankama. L'utilisateur reste responsable du respect des conditions d'utilisation du jeu.

This is an unofficial community project and is not affiliated with Ankama. Users remain responsible for complying with the game's terms of service.
