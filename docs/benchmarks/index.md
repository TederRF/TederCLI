---
hide:
  - toc
---

# Antenna benchmark gallery

Inspect real simulation traces, download the geometry and rerun the 2.45 GHz patch
with openEMS. Each example identifies the evidence available for that design.

<div class="rf-benchmark-feature" markdown>

![Front and back copper, with the feed marked on the rectangular patch](figures/patch.png)

## 2.45 GHz rectangular patch

A 50 × 50 mm FR-4 board with an inset feed. Two solver models share the same board
and copper geometry. Their resonances differ by 196 MHz in this preliminary comparison.

[Explore the patch benchmark](patch.md){ .md-button .md-button--primary }

</div>

<div class="grid cards" markdown>

-   **Printed dipole**

    ![Nominal printed dipole layout](figures/dipole-printed.png)

    **HFSS reference.** The stored tuned run reports 2.436 GHz resonance,
    −21.44 dB at resonance and 420 MHz sampled −10 dB bandwidth. The image shows
    the nominal starting geometry. [Download reference metrics](https://github.com/TederRF/TederCLI/blob/main/tests/golden/families/dipole-printed.json).

-   **Image-derived ground cut**

    ![Nominal image-derived ground cut geometry](figures/image-ground-cut.png)

    **HFSS reference.** The stored tuned run reports 2.471 GHz resonance and
    −19.19 dB at resonance. The image shows the nominal geometry from the
    [input silhouette](https://github.com/TederRF/TederCLI/blob/main/tests/golden/families/silhouette.png).
    [Download reference metrics](https://github.com/TederRF/TederCLI/blob/main/tests/golden/families/image-ground-cut.json).

-   **Wolf-shaped radiator**

    ![Wolf silhouette traced into a copper layout](../assets/wolf-patch.png)

    **Pre-solve example.** Inspect the source image, the copper outline and preserved
    cutouts in the [image tracing tutorial](../tutorials/image.md).

</div>
