
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix, accuracy_score
import joblib

# 1. Charger les caractéristiques
df = pd.read_csv("features.csv")

# 2. Séparer les données
train = df[df["session"].isin([1, 2, 3])]
test = df[df["session"] == 4]

X_train = train[["acc_std", "gyr_std"]]
y_train = train["label"]

X_test = test[["acc_std", "gyr_std"]]
y_test = test["label"]

# 3. Créer le modèle
modele = RandomForestClassifier(
    n_estimators=100,
    random_state=42
)

# 4. Entraîner le modèle
modele.fit(X_train, y_train)

# 5. Évaluer sur l'entraînement
pred_train = modele.predict(X_train)
accuracy_train = accuracy_score(y_train, pred_train)

# 6. Évaluer sur le test
pred_test = modele.predict(X_test)
accuracy_test = accuracy_score(y_test, pred_test)

print("===== COMPARAISON =====")
print("Accuracy entraînement :", accuracy_train)
print("Accuracy test :", accuracy_test)

# 7. Rapport de classification
print("\n===== RAPPORT DE CLASSIFICATION =====")
print(classification_report(y_test, pred_test))

# 8. Matrice de confusion
print("===== MATRICE DE CONFUSION =====")
print(confusion_matrix(y_test, pred_test))

# 9. Importance des caractéristiques
print("\n===== IMPORTANCE DES CARACTERISTIQUES =====")
for nom, importance in zip(
    X_train.columns,
    modele.feature_importances_
):
    print(nom, ":", round(importance, 4))

# 10. Sauvegarder le modèle
joblib.dump(modele, "modele_moteur.pkl")

print("\nModèle sauvegardé avec succès !")
