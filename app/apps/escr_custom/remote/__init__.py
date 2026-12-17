"""
Training on a rented GPU: a training sent to RunPod runs upstream's own task
in our remote-training worker, as usual, except for kraken's `fit`, which runs
on a pod of its own. See session.py for how, and deploy/README.md for setup.
"""
