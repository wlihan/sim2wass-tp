"""ViAt: Python reproduction of Ocean Engineering 352 (2026) 124517.

Yang X., Wang H., Zhang R., Sun S., Zhang M.,
"A deep learning method for spatiotemporal significant wave height estimation
with ship attitude compensation".

The package only does three things:
  * dataset/labeling -- turn sim2wass Unity+Crest runs into window samples
    (image window + attitude window + scalar Hs label); paper Stage I/II.
  * model/train       -- the ViAt network and its training/eval; Stage III/IV.
  * slidewin          -- the sliding-window inference of paper section 2.4.
"""

from .config import ViAtConfig

__all__ = ["ViAtConfig"]
