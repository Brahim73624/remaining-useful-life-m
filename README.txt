PROJET : SURVEILLANCE INTELLIGENTE D'UN MOTEUR
================================================

DESCRIPTION
-----------
Ce projet utilise un Raspberry Pi et un capteur MPU6050 pour surveiller les
vibrations d'un moteur. Un modèle Random Forest classe le moteur dans l'un des
états suivants : arrêté, fonctionnement normal ou vibration anormale.
Le système affiche l'état sur un écran OLED, commande une LED verte ou rouge et
un buzzer, et met à disposition un tableau de bord web accessible depuis un
téléphone. Il inclut aussi une estimation indicative de la durée de vie
restante (RUL).

FICHIERS
--------
run.py                    Programme principal pour Raspberry Pi
model1_classification.py  Entraîne le classificateur à partir de features.csv
model2_rul.ipynb          Notebook du modèle d'estimation de durée de vie
test_mpu.py               Test du capteur MPU6050
test_leds.py              Test des LED
test_buzzer.py            Test du buzzer
test_ecran.py             Test de l'écran OLED

FICHIERS DE DONNEES ET MODELES NECESSAIRES
------------------------------------------
Le programme principal run.py charge modele_moteur.pkl et importe RULEstimator
depuis rul.py. Le script model1_classification.py attend features.csv. Ces
fichiers ne sont pas présents dans la liste actuelle du projet : il faut les
ajouter ou les générer avant de lancer les scripts concernés.

La première calibration RUL crée rul_baseline.json. Supprimez ce fichier si
vous souhaitez refaire la calibration de la référence moteur sain.

MATERIEL PRINCIPAL
------------------
- Raspberry Pi avec interface I2C activée
- Capteur de vibrations MPU6050 (adresse I2C par défaut : 0x68)
- Ecran OLED SSD1306 I2C (adresse par défaut : 0x3C)
- LED verte connectée au GPIO BCM 17
- LED rouge connectée au GPIO BCM 27
- Buzzer connecté au GPIO BCM 22

Les numéros GPIO et les adresses I2C sont définis dans les scripts. Adaptez-les
si votre câblage est différent. Utilisez des résistances adaptées pour les LED
et un circuit de commande approprié pour le buzzer si nécessaire.

INSTALLATION
------------
Sur le Raspberry Pi, activez I2C, puis installez Python et les dépendances
requises par le projet. Les imports utilisés comprennent notamment :

Flask, gpiozero, luma.oled, Pillow, smbus, numpy, scikit-learn et joblib.

Exemple d'installation des dépendances Python (selon la configuration du Pi) :

    python3 -m pip install flask gpiozero luma.oled Pillow smbus2 numpy scikit-learn joblib

Remarque : run.py importe le module smbus. Sur Raspberry Pi OS, installez le
paquet système fournissant smbus (par exemple python3-smbus), ou adaptez le code
pour utiliser smbus2 si nécessaire. Respectez la méthode d'installation
recommandée par votre version de Raspberry Pi OS.

ENTRAINER LE CLASSIFICATEUR
---------------------------
Placez features.csv dans le même dossier que le script. Le fichier doit contenir
au minimum les colonnes session, acc_std, gyr_std et label. Le script utilise
les sessions 1, 2 et 3 pour l'entraînement et la session 4 pour l'évaluation.

    python model1_classification.py

Le modèle entraîné est enregistré sous modele_moteur.pkl.

DEMARRER LA SURVEILLANCE
------------------------
Après avoir placé modele_moteur.pkl et rul.py à côté de run.py, lancez sur le
Raspberry Pi :

    python3 run.py

Le serveur web écoute sur le port 5000. Depuis un appareil connecté au même
réseau, ouvrez dans un navigateur :

    http://ADRESSE_IP_DU_RASPBERRY:5000

Pour arrêter le programme, utilisez Ctrl+C dans le terminal. Le programme éteint
les sorties et libère les périphériques lors de l'arrêt normal.

TESTER LES COMPOSANTS
---------------------
Exécutez un seul test à la fois, sur le Raspberry Pi, après vérification du
câblage :

    python3 test_mpu.py
    python3 test_leds.py
    python3 test_buzzer.py
    python3 test_ecran.py

LIMITES
-------
La durée de vie restante est une estimation expérimentale et indicative. Le
modèle RUL du notebook est associé au jeu de données IMS ; sa pertinence dépend
des données d'entraînement, du moteur surveillé, du montage du capteur et de la
calibration. Elle ne remplace pas une inspection ou une maintenance
professionnelle.
