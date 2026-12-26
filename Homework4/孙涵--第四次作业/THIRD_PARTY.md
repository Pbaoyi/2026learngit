# Sources and acknowledgments

The local application and research experiments use different backends. External source checkouts, weights, sample archives and downloaded browser libraries are excluded from this repository. Review the upstream project and model terms for your intended use.

## Local reconstruction app

| Component | Source and version |
| --- | --- |
| FreeSplatter-O | [TencentARC/FreeSplatter at the pinned revision](https://github.com/TencentARC/FreeSplatter/tree/70ef1ff0a8b618d80aab6eaad3cc580536da2ece) · [upstream notice](https://github.com/TencentARC/FreeSplatter/blob/70ef1ff0a8b618d80aab6eaad3cc580536da2ece/LICENSE.txt) · [model](https://huggingface.co/TencentARC/FreeSplatter) |
| Native Gaussian rasterizer | [ashawkey/diff-gaussian-rasterization](https://github.com/ashawkey/diff-gaussian-rasterization/tree/8829d14f814fccdaf840b7b0f3021a616583c0a1) · [Gaussian Splatting license](https://github.com/ashawkey/diff-gaussian-rasterization/blob/8829d14f814fccdaf840b7b0f3021a616583c0a1/LICENSE.md) |
| Segmentation | [rembg 2.0.59](https://github.com/danielgatis/rembg) with U2NetP or optional ISNet |
| Browser | [GaussianSplats3D 0.4.7](https://github.com/mkkellogg/GaussianSplats3D) and [Three.js 0.160.0](https://github.com/mrdoob/three.js) |

The FreeSplatter notice includes a regional statement. The native rasterizer has separate noncommercial terms. The downloader verifies the FreeSplatter-O checkpoint against SHA-256 `2be98cc80e64dfc0bc2d20773c02565daf66ff6e77ea6995185a02a61218ac61`. Browser dependencies are fetched from npm with their MIT notices. The fetch script patches viewer disposal to preserve the application's own DOM container.

The optional demo download uses [Google Scanned Objects](https://fuel.gazebosim.org/1.0/GoogleResearch/models?category=Shoe), published by GoogleResearch. Laura Downs et al., *Google Scanned Objects: A High-Quality Dataset of 3D Scanned Household Items*, ICRA 2022. The three sample assets are [11pro_SL_TRX_FG](https://fuel.gazebosim.org/1.0/GoogleResearch/models/11pro_SL_TRX_FG), [Reebok_ZIGLITE_RUSH_AC](https://fuel.gazebosim.org/1.0/GoogleResearch/models/Reebok_ZIGLITE_RUSH_AC) and [adistar_boost_m](https://fuel.gazebosim.org/1.0/GoogleResearch/models/adistar_boost_m). Their [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) source metadata is saved with the downloads. The script converts selected rendered previews to PNG for local testing.

## Research and gallery

The public research module uses [gsplat](https://github.com/nerfstudio-project/gsplat) with PyTorch, NumPy and OpenCV. The rendered examples in `demo/` and `docs/` come from personal shoe reconstructions. The original experiments used [AnySplat](https://github.com/Sage-PhysicalAI/AnySplat) and its [model](https://huggingface.co/lhjiang/anysplat), incorporating [VGGT](https://github.com/facebookresearch/vggt). No copies of these weights, training datasets or original phone photos are included. Product names and marks visible in the renders belong to their respective owners.
