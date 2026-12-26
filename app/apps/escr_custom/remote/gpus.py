"""
Which GPU a training on RunPod gets: its user's choice of the cheapest, a
mid-range or the fastest one, always within RUNPOD_MAX_GPU_PRICE. The choice
is an order, not a filter: when none of its group is free, the others follow,
so that a training never waits while a GPU is free.

Cards are grouped by speed rather than by price, which doesn't follow it (an L4
costs more than an RTX 3090).
"""
import re

CHEAPEST, MID, FASTEST = CHOICES = ('cheapest', 'mid', 'fastest')

# RunPod's cards from the fastest, roughly, by NVIDIA's published figures; a card
# in neither group counts as slow
FAST_CARDS = ('B300', 'B200', 'H200', 'H100', 'RTX PRO 6000', 'RTX 5090', 'A100', 'RTX 4090',
              'L40S', 'RTX 6000 Ada', 'L40')
MID_CARDS = ('RTX 5000 Ada', 'RTX 5080', 'RTX PRO 4500', 'RTX 4080', 'RTX 4070 Ti',
             'RTX 3090 Ti', 'RTX A6000', 'A40', 'RTX 3090')
CARDS = [(card, re.compile(rf'\b{card}\b', re.IGNORECASE)) for card in FAST_CARDS + MID_CARDS]


def speed_rank(gpu):
    """The card's place in FAST_CARDS + MID_CARDS; their length if in neither."""
    name = f"{gpu['id']} {gpu['name']}"
    if 'MIG' not in name:  # a slice of a card
        for place, (_card, pattern) in enumerate(CARDS):
            if pattern.search(name):
                return place
    return len(CARDS)


def in_order(gpus, choice):
    """The (cloud, gpu) pairs of {cloud: gpus, cheapest first}, in the order to
    ask RunPod for them."""
    pairs = [(cloud, gpu) for cloud, found in gpus.items() for gpu in found]
    if choice == FASTEST:
        return sorted(pairs, key=lambda pair: speed_rank(pair[1]))
    if choice == MID:
        def group(pair):  # mid, then fast, then slow
            place = speed_rank(pair[1])
            return 1 if place < len(FAST_CARDS) else 0 if place < len(CARDS) else 2
        return sorted(pairs, key=group)
    return pairs
