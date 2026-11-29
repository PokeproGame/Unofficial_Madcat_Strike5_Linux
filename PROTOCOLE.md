# Protocole écran OLED — Mad Catz S.T.R.I.K.E.5 (0738:1108)

État : spécification issue de l'analyse statique (code managé + pilote noyau).
**Aucune écriture USB n'a encore été envoyée au clavier.** Les lignes marquées
« capture à faire » ne sont pas encore validées par une capture USB.

## 1. Identité et topologie USB

| Élément | Valeur | Preuve |
|---|---|---|
| VID:PID | `0738:1108` | `lsusb` (cette session) |
| bcdDevice | `1.14` | `journalctl -k` |
| Numéro de série USB | `Example#` | `/sys/class/hidraw/hidraw2/device/uevent` |
| Interface écran | **if2**, classe `0xFF` (constructeur), 2 endpoints bulk 64 o | `lsusb -v -d 0738:1108` |
| Endpoint bulk OUT | `0x04` | idem |
| Endpoint bulk IN | `0x83` | idem |
| Pilote Linux lié à if2 | **aucun** (`usbfs`) | `readlink /sys/bus/usb/devices/1-4:1.2/driver` → vide |

Les interfaces if0/if1/if3 sont des interfaces HID (`usbhid`) : clavier boot,
boutons du menu OLED (32 boutons, report ID 2), etc. Elles ne servent pas à
l'écran.

Côté Windows, `Sai1108.inf` associe `USB\VID_0738&PID_1108&MI_02` au pilote
`Said1108.sys` et déclare deux interfaces :

- `{4F36A365-17A9-4845-9350-8510FFDA655A}` = OLED bulk endpoint
  (`Sai1108.inf`, `GUID_OLED_BULK_ENDPOINT`) ;
- `{49DEEB98-4F0F-41BA-B61D-05CB75A278DE}` = mise à jour firmware.

Le code managé ouvre la première (`Saitek.Devices.decompiled.cs:1600`).

## 2. Deux canaux, deux types de transfert

Le pilote `Said1108.sys` expose à l'utilitaire Windows deux opérations, que
l'on retrouve dans le code managé :

1. **Requêtes constructeur** : `DeviceIoControl` `VendorOutCommand` /
   `VendorInCommand` (`Saitek.Devices.decompiled.cs:7590-7598`), sérialisées en
   `[request:u8][value:u16 LE][index:u16 LE]` (`SaitekDeviceIoctlData.Serialize`,
   `Saitek.Devices.decompiled.cs:7565-7586`).
2. **Écriture bulk** : `WriteFile` direct sur le handle de l'interface
   (`HidDevice.Write`, `Saitek.Devices.decompiled.cs:418-480`), utilisé pour
   envoyer l'image.

### 2.1 Traduction des IOCTL dans le pilote (preuve assembleur)

`Said1108.sys` (SHA-256 `d3b6d567…35599`), fonction `FUN_00011b88`
(`0x11b88`, EvtIoDeviceControl) :

- cas `0x222bcc` (`0x11ce4`) → **VendorOut** :
  - entrée ≥ 5 octets, sortie de longueur 0 ;
  - paquet de setup construit à `0x11d19` :
    - octet 0 = `0x40` (host→device, vendor, device) ;
    - octet 1 = `input[0]` (bRequest) ;
    - mots 2 et 4 = `input[1..2]` (wValue) et `input[3..4]` (wIndex) ;
  - données = `input[5..]`, longueur = `input_len - 5` ;
  - envoi par `FUN_000127a8` → `WdfUsbTargetDeviceSendControlTransferSynchronously`
    (descripteur mémoire handle, offset 5, longueur restante).
- cas `0x222bc8` (`0x11d64`) → **VendorIn** :
  - entrée de longueur exactement 5, sortie non vide ;
  - même setup mais octet 0 = `0xC0` (device→host, vendor, device) ;
  - envoi par `FUN_000126d0` (même API, descripteur mémoire de sortie).

Conséquence : sur le fil, une requête constructeur est un **transfert de
contrôle standard sur EP0** :

```
OUT : bmRequestType=0x40  bRequest=request  wValue=value  wIndex=index  wLength=len(data)
IN  : bmRequestType=0xC0  bRequest=request  wValue=value  wIndex=index  wLength=len(buffer)
```

### 2.2 Écriture de l'image (preuve assembleur)

`FUN_00011994` (`0x11994`, EvtIoWrite) récupère la mémoire de la requête, la
pipe stockée en `ctx+0x20` et sa taille max `ctx+0x30`, puis
`WdfUsbTargetPipeFormatRequestForWrite` + `WdfRequestSend`.

`FUN_00012370` (`0x12370`) remplit ces champs en parcourant **toutes les
interfaces** du périphérique (`WdfUsbTargetDeviceGetNumInterfaces` puis
`GetInterface`), puis tous leurs endpoints (`GetNumEndpoints` /
`GetConfiguredPipe`). Il ne retient que les pipes de type bulk
(`cmp DWORD PTR [rsp+0x2c], 3` à `0x124fb`) : le premier bulk IN va en
`ctx+0x18` (lecture), le premier bulk OUT en `ctx+0x20` (écriture). Les
interfaces if0/if1/if3 n'ont que des endpoints interrupt ; les seuls bulk du
clavier sont ceux de if2 (`0x83` IN, `0x04` OUT). L'image part donc en
**bulk OUT sur EP `0x04`**, sans en-tête.

La valeur `ctx+0x30` lue dans `WDF_USB_PIPE_INFORMATION` ne tronque pas la
requête : `EvtIoWrite` formate l'écriture avec le tampon complet (18 432 o) et
ne s'en sert que pour le compteur d'octets rendu à l'appelant.

## 3. Tableau des commandes observées

| Nom | Sens | bmRequestType | bRequest | wValue | wIndex | Données | Preuve code | Preuve pilote | Confiance |
|---|---|---|---|---|---|---|---|---|---|
| Préparer / valider l'image | OUT | `0x40` | `0x91` | `0x0000` | `0x0075` | aucune | `Strike5.decompiled.cs:3765` | `0x11ce4` | haute (code+pilote) |
| Luminosité | OUT | `0x40` | `0x91` | `0..63` | `0x00B8` | aucune | `Strike5.decompiled.cs:3689-3690` | `0x11ce4` | haute (code+pilote) |
| Lire VID | IN | `0xC0` | `0x90` | `0x0000` | `0x0000` | 2 o | `Saitek.Devices.decompiled.cs:1091-1101` | `0x11d64` | haute (code+pilote) |
| Lire PID | IN | `0xC0` | `0x90` | `0x0000` | `0x0001` | 2 o | `…:1104-1113` | `0x11d64` | haute |
| Lire révision | IN | `0xC0` | `0x90` | `0x0000` | `0x000A` | 2 o | `…:1116-1125` | `0x11d64` | haute |
| Lire type | IN | `0xC0` | `0x90` | `0x0000` | `0x000B` | 2 o | `…:1128-1143` | `0x11d64` | haute |
| Lire n° série (8×2 o) | IN | `0xC0` | `0x90` | `0x0000` | `2..9` | 2 o | `…:1178-1201` | `0x11d64` | haute |
| Écrire type (persistant) | OUT | `0x40` | `0x91` | type | `0x000B` | aucune | `…:1146-1154` | `0x11ce4` | **à éviter** |
| Écrire n° série (persistant) | OUT | `0x40` | `0x91` | caractère | `2..9` | aucune | `…:1157-1175` | `0x11ce4` | **à éviter** |
| Sauver en EEPROM | OUT | `0x40` | `0x91` | `0x0051` | `0x0070` | aucune | `…:1086-1089` | `0x11ce4` | **à éviter** |

Les trois dernières écrivent en mémoire persistante : hors périmètre.

## 4. Format de l'image

Preuves : `Strike5.decompiled.cs:3541` (`new byte[18432]`), `:3529`
(`BmpBufferSize = 18432`), `:3602` (`Rectangle(0,0,96,96)`), `:3793-3802`
(`ConvertBitmapToData`).

- Dimensions : **96 × 96**.
- Profondeur : `PixelFormat` `135174` = **Format16bppRgb565** (2 o/pixel,
  little-endian).
- Taille totale : `96 × 96 × 2 = 18 432` octets, aucun en-tête.
- Orientation : le bitmap subit `RotateFlip(RotateFlipType)6`, soit
  `Rotate180FlipX` (= miroir vertical), avant `Marshal.Copy` des lignes
  (`:3797-3799`). Le tampon envoyé est donc l'image **retournée verticalement**
  (ligne 0 du tampon = ligne 95 du bitmap).
- Le bitmap est ensuite remis dans son orientation d'origine (`:3801`).

Séquence d'une mise à jour (timer de 34 ms, `:3762-3782`) :

1. `VendorCommandOut(0x91, 0x0000, 0x0075)` ;
2. `Write(frame_18432)` sur l'interface 2 ;
3. en cas d'échec de l'écriture : nouvelle tentative après 1 s.

## 5. Séquence d'initialisation observée

À la construction de l'écran (`Strike5.decompiled.cs:3615-3626`), l'utilitaire
crée les menus et règle la luminosité à 100 %, ce qui envoie immédiatement
`VendorCommandOut(0x91, 63, 0xB8)`. Aucune autre commande d'initialisation de
l'écran n'est visible. Le menu affiché au démarrage est « AppLaunch » ; l'horloge
est le dernier élément du menu (index 8), activée par les boutons.

## 6. Boutons du menu (pour information)

Interface if1, report ID 2, 32 boutons. Usages utilisés par l'utilitaire
(`Strike5.decompiled.cs:3501-3508`) : `0x0009000F` (menu suivant),
`0x00090010` (menu précédent), `0x00090013`/`0x00090014` (droite/gauche),
`0x00090011`/`0x00090012` (haut/bas). Non nécessaire pour afficher l'heure.

## 7. Inconnues / points à valider

1. **Sémantique exacte de `0x91/0x0000/0x0075`** : « prepare/commit » de la
   frame ? Le code l'envoie avant chaque écriture ; le pilote ne fait que le
   relayer.
2. **Taille de transfert maximale** de la pipe bulk OUT côté pilote
   (`ctx+0x30`) : non extraite. Une écriture libusb unique de 18 432 octets
   devrait être découpée par la pile USB en paquets de 64 o.
3. **Fréquence / timeout** : l'utilitaire réessaie à 1 s en cas d'échec ;
   l'écriture est faite sans timeout (`useTimeout:false`).
4. **Absence de capture USB** : aucune trame `usbmon`/Wireshark de
   l'utilitaire Windows n'a encore été fournie. Les commandes ci-dessus sont
   prouvées par le code managé **et** le pilote, pas encore par une capture.
5. **Première écriture** : doit être précédée d'un accord explicite et, si
   possible, de la lecture seule de la VID (commande IN `0x90/0/0`) pour
   valider le format de contrôle sur le matériel réel.

## 8. Accès Linux

- Interface 2 sans pilote noyau → `libusb`/`pyusb`, pas `/dev/hidraw`.
- Le nœud `/dev/bus/usb/001/015` est en `root:root` : il faut soit `sudo`,
  soit une règle udev (à proposer, non installée).
- Les boutons restent accessibles via `/dev/hidraw3` (if1), également en
  `root:root` actuellement.

## 9. Module E.Y.E. — menus officiels et boutons (ajout 2026-11-24)

Preuve : `Strike5.decompiled.cs:3618-3626` (ordre d'ajout à `m_menuItems`).
L'index du menu est aussi l'index du segment du cercle extérieur.

| Index | Classe officielle | Rôle |
|---|---|---|
| 0 | `AppLaunch` | lanceur d'applications (`Strike5AppLaunch.xml`, 12 entrées max) |
| 1 | `Volume` | volume général (`AudioManager.MasterVolume`) |
| 2 | `Mic` | volume micro (`AudioManager.MicrophoneVolume`) |
| 3 | `LedBrightness` | **luminosité OLED**, pas le rétroéclairage des touches |
| 4 | `CountdownTimer` | 10 s, couleur rouge `(255,0,0)` |
| 5 | `CountdownTimer` | 30 s, couleur verte `(0,255,0)` |
| 6 | `CountdownTimer` | 60 s, couleur bleue `(0,0,255)` |
| 7 | `StopWatch` | chronomètre |
| 8 | `Clock` | horloge (mode par défaut à l'ouverture : `m_menuItemsCurrent=0`) |

**Important** : `Event_BrightnessControl_ValueChanged` (`:3685-3694`) envoie
` VendorCommandOut(0x91, Value*0.63, 0xB8)` — la **même commande** que celle
déjà implémentée dans `strike5_oled.set_brightness()`. Le rétroéclairage des
touches n'est donc pas pilotable par cette commande.

### 9.1 Rendu des segments (`:3834-3852`)

- 9 segments, espacement `5°`, largeur `(360-5*9)/9 = 35°`, décalage initial `-67°`.
- Pen actif : blanc `(255,255,255)`, inactif : gris `(128,128,128)`, épaisseur 6.
- Un item peut forcer la couleur de **son** segment via `SegmentColour`
  (ex. minuteur rouge/vert/bleu) ; sinon c'est la couleur du pen.
- Notre reproduction conserve le blanc/inactif mais colore le segment
  **sélectionné en vert** (choix utilisateur).

### 9.2 Mapping des boutons (`:3501-3509`, `:3862-3890`)

`Button` est un usage HID : `0x00090000 | n`. Dans le report ID 2 (32 bits,
usage 1..32), le bit est `n-1`. Le clavier émet sur **front montant** et le
logiciel réagit sur **front descendant**.

| Usage | Valeur déc. | Bit | Action |
|---|---|---|---|
| `0x0009000F` | 589839 | 14 | `MenuNext` |
| `0x00090010` | 589840 | 15 | `MenuPrevious` |
| `0x00090011` | 589841 | 16 | `Up` |
| `0x00090012` | 589842 | 17 | `Down` |
| `0x00090013` | 589843 | 18 | `Right` = `BezelClockwise` |
| `0x00090014` | 589844 | 19 | `Left` = `BezelAnticlockwise` |

La rotation du cadran E.Y.E. est donc **déjà couverte** par les bits 18/19 :
elle n'a pas besoin du report ID 1 (`AC Pan`).

**Vérifié sur matériel** (`--dump-input`) : le bit 11 (`0x0800`) est
toujours à 1 (bit d'état, sans doute « module présent »). Les bits relevés
sont `0x4800` (next), `0x8800` (prev), `0x10800` (up), `0x20800` (down),
`0x40800` (right), `0x80800` (left) — mapping confirmé. Le logiciel officiel
réagit sur front descendant, ce que fait aussi le daemon.

⚠️ Le noeud `/dev/hidraw3` reste `root:root 0600` tant que la règle udev
`SUBSYSTEM=="hidraw"` n'est pas installée : le daemon tourne mais ignore les
boutons. Diagnostic : `python3 strike5_eye.py --check`.

## 10. Port C / démarrage au boot

Le daemon Python a été reproduit en C sans dépendance externe :

- `strike5_eye.c` : accès direct `usbfs` (`USBDEVFS_CLAIMINTERFACE`,
  `USBDEVFS_CONTROL`, `USBDEVFS_BULK`) et `hidraw`, rendu RGB565 par blitting.
- `eye_icons.py` → `gen_assets.py` → `eye_assets.h` : polices 1-bit et icônes
  RGB565 générées à la compilation, embarquées dans le binaire.
- `strike5-eye` : binaire ELF (~47 Ko),Compilé avec `gcc -O2 -Wall -Wextra -o strike5-eye strike5_eye.c -lm`.
- `apps.tsv` (format `nom<TAB>commande<TAB>icône`) est lu depuis
  `$HOME/.config/strike5-eye/apps.tsv` ; les valeurs par défaut sont intégrées.

Le rendu final n'affiche aucun libellé texte sauf dans le lanceur d'applications
(`APP`) : minuteurs, volume, micro, luminosité et chrono n'affichent que les
chiffres et leur icône/jauge ; les minuteurs reprennent la disposition de
l'horloge : minutes en haut, secondes en bas, de la même couleur (rouge/vert/bleu). Le binaire expose `--check` (droits OLED/hidraw), `--dry-run` (boucle
sans écriture USB), `--mode NAME` et `--snapshot fichier.ppm` (aperçu hors
matériel). Le service `strike5-eye-c.service` est un service utilisateur ;
`install-eye-c.sh` active le *linger* (`sudo loginctl enable-linger $USER`) pour
que le manager utilisateur — et donc le daemon — démarre au boot, avant le
login graphique. L'audio (`wpctl`/`pactl`) et le lanceur restent dans la session
utilisateur, ce qui évite un daemon root.

Un paquet relogeable est fourni dans `deploy/` (et `strike5-eye-linux.tar.gz`) :
binaire + règle udev + unit systemd + `install.sh`, sans chemin codé en dur.

Dans le lanceur `APP`, la validation est le **même bouton que le démarrage du
chrono** : `Up` (bit 16). La rotation (bits 18/19) change l'entrée sélectionnée.
Le lancement est journalisé (`Lancement app : ...`) et le `OK` passe au vert
pendant 1 s sur l'OLED. Le service définit `DISPLAY=:10` et
`XAUTHORITY=%h/.Xauthority` (session xrdp) pour que les GUI démarrées par le
daemon s'affichent dans la session de l'utilisateur.

**Piège corrigé (dock/rebranchement)** : `busnum` et `devnum` dans sysfs sont
**décimaux**. Les lire avec `%x` transforme `devnum=13` en `0x13` = 19, d'où
`/dev/bus/usb/001/019` inexistant et boucle de redémarrage du service. Le code
utilise maintenant `%d` pour ces deux champs (`%x` reste réservé à
`idVendor`/`idProduct`). Les noeuds hidraw sont aussi découverts dynamiquement :
sur le dock ils sont passés de 2/3/4 à 8/9/10, et les deux versions C et Python
les retrouvent seules.

## 11. Faisabilité d'un binaire « dans le clavier » (plug & play)

**Conclusion : non, pas avec les éléments disponibles.** Le clavier accepte une
mise à jour de firmware via un bootloader constructeur, mais aucun mécanisme
de stockage/exécution de code utilisateur n'est exposé.

Preuves :

- Le pilote Windows `Sai1108.inf` enregistre bien une interface de firmware
  `{49DEEB98-…}` sur `USB\VID_0738&PID_1108&MI_02`, et
  `FirmwareFlammableDevice` bascule dans le bootloader avec
  `VendorCommandOut(0x91, 0x504F, 0x5F)`
  (`Saitek.Devices.decompiled.cs:2516-2534`, `:2857-2890`). Le format est un
  `.dld` texte converti en paquets bootloader de 64 octets avec checksum
  (`:2224-2238`, `:2315-2384`, `:2386-2435`).
- **Aucune image de firmware** (`.dld/.bin/.hex/.srec/.fw`) n'existe dans les
  samples : seulement les pilotes, DLL et `Strike5.exe`.
- `SaveValuesToEeprom()` n'écrit que des valeurs d'identité
  (`0x91/0x0051/0x0070`, `:1086-1175`). Les profils/macros sont des fichiers
  **hôte** (`*.pr0`, `Strike5AppLaunch.xml`, `Strike5.decompiled.cs:1112,
  2544-2546`) pilotés par IOCTL (`TorontoDevice`, `:8732-9101`) — pas du code
  exécuté par le clavier. Le lanceur officiel fait `Process.Start` sur le PC
  (`:637-660`).
- L'OLED est un **framebuffer RAM poussé par l'hôte** : `new byte[18432]`
  (96×96×2 RGB565, `:3529,3541,3602`), puis à chaque tick
  `0x91/0/0x0075` + écriture bulk de toute la frame (`:3765-3772,
  3793-3802`). L'horloge et les minuteurs sont calculés par `DateTime.Now`
  et `System.Timers.Timer` sur le PC (`:1343-1391`). Aucun
  `UploadData`/`StoreFrame` n'est exposé par `OledBulkEndpointDevice`
  (`Saitek.Devices.decompiled.cs:1598-1611`).

En pratique : reflasher une image constructeur compatible est la seule voie
« code embarqué », mais elle demande un uploader hôte, le bootloader, une image
signée/compatible — et ne fournit toujours pas d'API pour notre daemon.
Le paquet `deploy/` rend donc le driver **portable**, pas le clavier autonome.
