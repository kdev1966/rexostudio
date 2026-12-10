# ADR 0002 — embedkit installé depuis son propre dépôt

- **Statut** : accepté
- **Date** : 10 décembre 2026
- **Décideur** : porteur du projet

## Contexte

L'environnement d'effets (`.effets/venv`) utilisait une copie figée d'embedkit dans
`vendor/embedkit`, chargée par `PYTHONPATH`. Rexo et Alrawi en avaient chacun une autre
copie : trois versions divergentes de la même bibliothèque.

## Décision

1. embedkit a son propre dépôt public, [kdev1966/embedkit](https://github.com/kdev1966/embedkit)
   (Apache-2.0), partagé par Rexo Studio, Rexo et Alrawi.
2. Rexo Studio l'installe dans `.effets/venv` comme les autres paquets : la roue de la version
   publiée est ajoutée à `scripts/effets-requirements.txt` avec son SHA-256
   (`--require-hashes --only-binary :all:`). `vendor/` est supprimé, `PYTHONPATH` n'est plus utilisé.
3. Le changement local de la copie (ONNX Runtime sur le processeur seul, sauf
   `EMBEDKIT_ONNX_PROVIDERS`) fait partie d'embedkit depuis la version 0.1.0.
4. L'installeur considère l'environnement d'effets incomplet tant qu'embedkit n'y est pas à la
   version demandée : un environnement installé avant ce changement est complété.

## Conséquences

- Une seule version d'embedkit à maintenir ; une mise à jour = changer l'adresse et l'empreinte
  dans `scripts/effets-requirements.txt`.
- L'installation de l'environnement d'effets télécharge aussi la roue d'embedkit depuis GitHub.
- Les modèles restent dans le magasin partagé `~/.local/share/kdev-models/embedkit`.
