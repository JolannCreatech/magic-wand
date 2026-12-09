# Acquisition MPU6050

Petite interface graphique (Tkinter) pour enregistrer des gestes MPU6050 en CSV.
Chaque enregistrement dure 2 s à la fréquence choisie (100 Hz par défaut, soit
200 échantillons) et contient les valeurs normalisées des 6 axes ainsi que les
métadonnées. Chaque axe est normalisé sur la fenêtre : moyenne 0, variance 1.

L'interface affiche deux graphes temps réel (accéléromètre et gyroscope) : une
case à cocher par axe (X, Y, Z) permet de l'afficher ou de le masquer. Un
sélecteur **Graphes / Valeurs brutes** permet de basculer à tout moment entre
les courbes et les valeurs numériques des 6 axes.

## Matériel

- MPU6050 branché en I2C : `SDA → GPIO 5`, `SCL → GPIO 6` (modifiable dans `../AI/AI.ino`).
- Carte flashée avec le sketch `../AI/AI.ino` (sortie série CSV à 115200 bauds).

## Installation

```bash
uv sync
```

## Lancement

```bash
uv run data-acquisition
```

1. Brancher la carte, cliquer sur `↻` si besoin, choisir le port (`/dev/cu.usbmodem…`
   sur macOS), garder 115200 bauds puis cliquer sur **Connecter**.
2. Les deux graphes affichent les valeurs brutes en direct (accéléromètre en g,
   gyroscope en °/s). Décocher `X`, `Y` ou `Z` masque l'axe correspondant. Le
   sélecteur **Graphes / Valeurs brutes** permet d'afficher à la place les
   valeurs numériques des 6 axes.
3. Renseigner le **Prénom**, choisir la **Classe** (cercle, eclair, fente, huit,
   expe, bruit) et la **Fréquence** d'échantillonnage (100 Hz par défaut, modifiable).
4. Cliquer sur **Enregistrer (2 s)** et réaliser le geste. L'enregistrement
   s'arrête tout seul quand le nombre d'échantillons cible est atteint
   (fréquence × 2 s, soit 200 à 100 Hz).
5. Le fichier est créé dans `data/` avec le nom `personne_classe_001.csv`
   (ex. `jolann_cercle_001.csv`). Le numéro s'incrémente automatiquement pour
   chaque couple personne/classe : `002`, `003`, etc.

## Format du CSV

| Colonne | Contenu |
| --- | --- |
| `timestamp` | date/heure de réception (ISO 8601, millisecondes) |
| `t_s` | temps relatif au début de l'enregistrement (s) |
| `ax_z`, `ay_z`, `az_z` | accélération normalisée (z-score) |
| `gx_z`, `gy_z`, `gz_z` | vitesse angulaire normalisée (z-score) |
| `personne` | prénom saisi |
| `classe` | classe du geste |
| `numero_echantillon` | numéro de l'enregistrement (identique au nom de fichier) |
| `frequence_hz` | fréquence d'échantillonnage cible |

Chaque axe est normalisé séparément sur la fenêtre de 2 s : moyenne 0 et
variance 1 (écart-type de population). Les valeurs sont donc des z-scores,
sans unité.

Exemple :

```csv
timestamp,t_s,ax_z,ay_z,az_z,gx_z,gy_z,gz_z,personne,classe,numero_echantillon,frequence_hz
2026-12-09T14:30:12.345,0.0000,-0.421500,0.812300,-0.110400,0.032100,-0.945200,0.271800,jolann,cercle,1,100
```

Le sketch `AI.ino` envoie une ligne CSV par échantillon à environ 100 Hz :

```text
ax,ay,az,gx,gy,gz,temp
```

Seuls les 6 axes sont conservés dans le fichier final, normalisés par axe
(moyenne 0, variance 1). La fréquence choisie est une cadence d'écriture : si le
flux du MPU est plus rapide, les échantillons en trop sont ignorés
(sous-échantillonnage).
