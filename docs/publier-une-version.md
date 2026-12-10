# Publier une version de Rexo Studio

Trois étapes, sur le MacBook.

## 1. Fabriquer l'archive

```bash
./scripts/preparer_version.sh 1.0.2
```

Le script refuse s'il reste des fichiers non enregistrés dans git ou si un test échoue.
Résultat : `dist/RexoStudio-1.0.2-macOS.zip` (environ 41 Mo) et son empreinte `.sha256`.

## 2. La déposer sur Google Drive

1. Glisser `dist/RexoStudio-1.0.2-macOS.zip` dans Google Drive.
2. Partager : « Tous les utilisateurs disposant du lien ».
3. Copier le lien.

## 3. Envoyer le lien au photographe

Par WhatsApp, Messenger ou AirDrop. Il n'a rien d'autre à savoir.

---

## Ce que fait le photographe

| | Il fait | Il se passe tout seul |
|---|---|---|
| **Installer** | Ouvre le lien, double-clique sur l'archive téléchargée, puis sur **Installer Rexo Studio** (la première fois : clic droit > Ouvrir) | La page vérifie le Mac, télécharge ce qu'il faut et pose l'icône sur le Bureau. L'archive et le dossier décompressé vont ensuite à la Corbeille. |
| **Travailler** | Clique sur l'icône **Rexo Studio** du Bureau | Rexo s'ouvre dans le navigateur. |
| **Personnaliser** | ⚙ **Paramètres** : nom du studio, photographe, contact, logo | Le carton de fin les reprend sur les génériques et les teasers. |
| **Mettre à jour** | Installe la nouvelle archive comme la première fois | L'application est remplacée ; ses événements, ses modèles et ses paramètres restent. |
| **Désinstaller** | ⚙ **Paramètres** > **Désinstaller Rexo Studio…** | Une fenêtre demande confirmation, ferme Rexo, range tout à la Corbeille. Les événements restent, sauf « Tout retirer ». |

Il n'a jamais à ouvrir le dossier de l'application.

## Où sont les choses (pour le développeur)

| Quoi | Où |
|---|---|
| Application | `~/Applications/Rexo Studio` (dans le dossier de départ) |
| Icône | `~/Desktop/Rexo Studio.app` |
| Événements des clients | `~/RexoStudio/Evenements` |
| Paramètres du studio, logo | `~/Library/Application Support/Rexo Studio` |
| Journal | `~/Library/Logs/RexoStudio.log` |
