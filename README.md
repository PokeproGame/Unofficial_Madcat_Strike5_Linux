# Driver E.Y.E. portable — Mad Catz S.T.R.I.K.E.5 (0738:1108)
Packet créé avec assistance de l'ia et du skill reverse engineer anything: https://github.com/morluto/rea

Paquet autonome inspiré par le driver officiel de 2017 windows 10 pour reproduire les 9 fonctions du module OLED sur une autre
machine Linux. Le binaire est compilé en C, sans dépendance Python/Pillow/libusb.

## Installation

```bash
# copier ce dossier sur la machine cible
cd strike5-eye-driver
./install.sh
```

Le script demande le mot de passe sudo pour :

- installer `/etc/udev/rules.d/99-strike5-oled.rules` ;
- activer le *linger* de l'utilisateur (`loginctl enable-linger`) pour que le
  service démarre au boot du poste.

Si la session graphique n'est pas sur `DISPLAY=:10` (xrdp), relancer avec :

```bash
EYE_DISPLAY=:0 ./install.sh
```

## Contenu

| Fichier | Rôle |
|---|---|
| `strike5-eye` | binaire x86_64 prêt à l'emploi |
| `strike5_eye.c`, `eye_assets.h` | sources C + icônes/polices embarquées |
| `build.sh` | recompilation sur place (`gcc`, déjà généré) |
| `apps.tsv` | lanceur : `nom<TAB>commande<TAB>icône` |
| `99-strike5-oled.rules` | accès OLED + hidraw (`uaccess`, `plugdev` si présent) |
| `strike5-eye.service` | unit systemd utilisateur |
| `python/` | version Python de référence (pyusb + Pillow requis) |
| `PROTOCOLE.md` | protocole USB, mapping des boutons, notes de RE |

## Commandes utiles

```bash
~/.local/bin/strike5-eye --check              # droits OLED/hidraw
~/.local/bin/strike5-eye --dry-run            # boucle sans écriture USB
~/.local/bin/strike5-eye --mode T30 --snapshot /tmp/t30.ppm
journalctl --user -u strike5-eye.service -f
```

## Commandes du module E.Y.E.

| Bouton | Action |
|---|---|
| `next` / `prev` | changer de fonction |
| rotation / `right` / `left` | régler la valeur ou parcourir les apps |
| `up` | démarrer/pauser le chrono, lancer l'app sélectionnée |
| `down` | reset chrono / minuteur |

Le `OK` du lanceur passe au vert 1 s après un lancement.

## Limite importante

Le clavier **ne peut pas exécuter ce code lui-même** : l'OLED est un framebuffer
RAM alimenté par l'hôte, et les actions audio/lanceur sont calculées côté PC.
Ce paquet rend le driver **portable**, pas le clavier autonome plug & play.

testé avec succès sur Ubuntu 26.04