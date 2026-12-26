# A closer look at the surface

These are paired renders from a personal collection of shoes photographed with a phone. The same camera and Gaussian geometry were used for each pair. The earlier renderer used a single expected depth. The V21 candidate adds two visible layers, photo reprojection and optional local texture charts.

| Area | Earlier render | V21 candidate |
| --- | --- | --- |
| Side badge | ![Earlier badge](5890-base.png) | ![V21 badge](5890-joint.png) |
| Printed insole | ![Earlier lettering](5902-base.png) | ![V21 lettering](5902-joint.png) |
| Lace crossing | ![Earlier lace](5939-base.png) | ![V21 lace](5939-joint.png) |

On the blue badge the letters separate more clearly. On the insole the V has a better angle, while the E still appears doubled near the tongue. The lace example uses automatic projection alone. The changes around the knot are smaller.

## How the images were made

We used 20 registered input photos per shoe in the research pipeline. A Gaussian cloud and camera poses from earlier AnySplat experiments were held fixed. The renderer accumulates visible mass and depth moments over 32 depth bins, separates supported foreground and background layers, and checks visibility before sampling the source images. This can reduce the amount of color borrowed from the wrong side of a lace. An area hidden in every input still has no reliable texture.

Seven small regions were marked manually in input images across three shoes. For each region a locally fitted plane maps the original texture to the target camera. Of the seven evaluation crops, the badge and insole above received a substantial contribution from this step. The held-out photos were used for evaluation only, never as texture sources.

## What changed

The following development measurements compare five shoes with 32 held-out photos. The 896-pixel measurements are averaged within each shoe and then across shoes. Edge scores use 15 text or badge regions and 17 occlusion regions. The 7 high-resolution crops are a subset of these views, rendered in 2688-pixel camera coordinates and weighted equally.

| Measurement | Earlier | V21 automatic | V21 with selected regions |
| --- | ---: | ---: | ---: |
| LPIPS ↓ | 0.06573 | 0.06553 | 0.06547 |
| PSNR in dB ↑ | 21.135 | 21.190 | 21.191 |
| Occlusion edge F1 ↑ | 0.74952 | 0.75374 | 0.75374 |
| Text edge F1 ↑ | 0.72678 | 0.72784 | 0.72499 |
| Fine detail match at original pose ↑ | 0.38915 | 0.38707 | 0.38848 |
| Fine detail match with shared alignment ↑ | 0.42438 | 0.42801 | 0.43896 |

Fine detail match compares high-frequency luminance bands and penalizes contrast mismatch. Shared alignment uses the same offsets for every method, selected from a prior render at a coarser frequency, up to six pixels per tile. It helps distinguish small shifts from blur. Five of seven crops improved after alignment and only three improved at the original pose. A slanted badge and metal eyelets regressed in both comparisons. Alpha stayed identical.

The same views were examined repeatedly during development. The table describes this collection only. It does not measure generalization, text recognition or smoothness during continuous rotation. The private source photos, custom weights and calibration files are excluded. The [synthetic example](../research/synthetic.py) checks the extracted rendering code independently of those assets.
