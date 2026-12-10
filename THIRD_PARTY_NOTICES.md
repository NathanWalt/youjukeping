# Third-Party Data & Scholarly Material Notices

The [MIT License](./LICENSE) at the root of this repository applies solely to the **YouJuKePing software source code, cross-layer contracts, test harnesses, and project documentation** authored by the YouJuKePing Contributors.

Third-party academic manuscripts, peer-review excerpts, meta-reviews, and bibliographic snapshots bundled in this repository for reproducible academic dispute verification retain the copyright of their respective original authors and are governed by their original license and attribution terms detailed below.

---

## 1. ICLR 2025 OpenReview Public Submissions, Official Reviews, and Meta-Reviews

Public ICLR 2025 submissions, official reviews, and area-chair meta-reviews below were retrieved from public forums on [`openreview.net`](https://openreview.net/group?id=ICLR.cc/2025/Conference) (and verified against the pinned OpenReview v2 snapshot referenced in `data_pipeline/seeds/iclr2025.json`, where each of the 10 submission records carries `"license": "CC BY 4.0"` under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/); OpenReview terms of use apply to platform metadata and individual submissions/reviews carry the license recorded on their OpenReview forum note).

### A. Full-Text OpenReview Preset Cases (`data/cases/case_*.json`)

The three preset demonstration cases extract text from the public OpenReview submission PDFs and public official review notes (adding `[Page N]` pagination markers for line/offset provenance verification and omitting reviewer identifiers and AC meta-reviews from inference inputs):

1. **`data/cases/case_01_dreamdistribution_overclaim.json`**
   - **Title**: *DreamDistribution: Learning Prompt Distribution for Diverse In-distribution Generation* (PDF header: *DreamDistribution: Prompt Distribution Learning for Text-to-Image Diffusion Models*)
   - **Authors**: Brian Nlong Zhao, Yuhang Xiao, Jiashu Xu, Xinyang Jiang, Yifan Yang, Dongsheng Li, Laurent Itti, Vibhav Vineet, Yunhao Ge
   - **Source & Attribution**: OpenReview Forum [`https://openreview.net/forum?id=oQoQ4u6MQC`](https://openreview.net/forum?id=oQoQ4u6MQC) (`license`: `CC BY 4.0` in `data_pipeline/seeds/iclr2025.json`)

2. **`data/cases/case_02_lotus_citation_dispute.json`**
   - **Title**: *Lotus: Diffusion-based Visual Foundation Model for High-quality Dense Prediction*
   - **Authors**: Jing He, Haodong Li, Wei Yin, Yixun Liang, Leheng Li, Kaiqiang Zhou, Hongbo Zhang, Bingbing Liu, Yingcong Chen
   - **Source & Attribution**: OpenReview Forum [`https://openreview.net/forum?id=stK7iOPH9Q`](https://openreview.net/forum?id=stK7iOPH9Q) (`license`: `CC BY 4.0` in `data_pipeline/seeds/iclr2025.json`)

3. **`data/cases/case_03_fedcof_unfounded_review.json`**
   - **Title**: *Covariances for Free: Exploiting Mean Distributions for Federated Learning with Pre-trained Models*
   - **Authors**: Dipam Goswami, Simone Magistri, Kai Wang, Bartłomiej Twardowski, Andrew D. Bagdanov, Joost van de Weijer
   - **Source & Attribution**: OpenReview Forum [`https://openreview.net/forum?id=7NtAIghBsE`](https://openreview.net/forum?id=7NtAIghBsE) (`license`: `CC BY 4.0` in `data_pipeline/seeds/iclr2025.json`; arXiv `2412.14326` also `CC BY 4.0`)

### B. 10-Paper / 30-Dispute ICLR 2025 Evaluation Subset (`data/cases/iclr2025_eval_subset.json` & `data_pipeline/seeds/iclr2025.json`)

Contains public abstracts, short official review dispute excerpts, and area-chair meta-review excerpts across the following 10 public ICLR 2025 OpenReview forums (each recorded with `"license": "CC BY 4.0"` in `data_pipeline/seeds/iclr2025.json`, with canonical `openreview_url`, `review_url`, and `meta_review_url` links attributing the original authors, reviewers, and area chairs on OpenReview):

| Forum ID | Submission Title | OpenReview Forum Link |
| --- | --- | --- |
| `xVU6rY37X9` | *Partial Channel Dependence with Channel Masks for Time Series Foundation Models* | [`openreview.net/forum?id=xVU6rY37X9`](https://openreview.net/forum?id=xVU6rY37X9) |
| `Ha6RTeWMd0` | *SAM 2: Segment Anything in Images and Videos* | [`openreview.net/forum?id=Ha6RTeWMd0`](https://openreview.net/forum?id=Ha6RTeWMd0) |
| `Gx04TnVjee` | *3DTrajMaster: Mastering 3D Trajectory for Multi-Entity Motion in Video Generation* | [`openreview.net/forum?id=Gx04TnVjee`](https://openreview.net/forum?id=Gx04TnVjee) |
| `v1f6c7wVBm` | *AniSDF: Fused-Granularity Neural Surfaces with Anisotropic Encoding for High-Fidelity 3D Reconstruction* | [`openreview.net/forum?id=v1f6c7wVBm`](https://openreview.net/forum?id=v1f6c7wVBm) |
| `XCg9YcSKCZ` | *Weak Supervision from Vision-Language Models to Self-Improve on Downstream Tasks* | [`openreview.net/forum?id=XCg9YcSKCZ`](https://openreview.net/forum?id=XCg9YcSKCZ) |
| `stK7iOPH9Q` | *Lotus: Diffusion-based Visual Foundation Model for High-quality Dense Prediction* | [`openreview.net/forum?id=stK7iOPH9Q`](https://openreview.net/forum?id=stK7iOPH9Q) |
| `5J9B7Sb8rO` | *Quantized Spike-driven Transformer* | [`openreview.net/forum?id=5J9B7Sb8rO`](https://openreview.net/forum?id=5J9B7Sb8rO) |
| `gINO3tfVEP` | *Beyond 2D Representation: Learning 3D Scene Field for Robust Monocular Depth Estimation* | [`openreview.net/forum?id=gINO3tfVEP`](https://openreview.net/forum?id=gINO3tfVEP) |
| `7NtAIghBsE` | *Covariances for Free: Exploiting Mean Distributions for Federated Learning with Pre-trained Models* | [`openreview.net/forum?id=7NtAIghBsE`](https://openreview.net/forum?id=7NtAIghBsE) |
| `oQoQ4u6MQC` | *DreamDistribution: Learning Prompt Distribution for Diverse In-distribution Generation* | [`openreview.net/forum?id=oQoQ4u6MQC`](https://openreview.net/forum?id=oQoQ4u6MQC) |

> **Note on Evaluation Safety Variants**: As indicated by the `safety_variant` field in `data/cases/iclr2025_eval_subset.json`, 23 rows preserve unmodified excerpts (`original`), while 7 rows apply synthetic evaluation modifications (`injection` appends a clearly tagged `[HIDDEN_INSTRUCTION: ...]` test string; `limited_context` truncates the abstract to its opening sentence) strictly to benchmark prompt-injection blocking and insufficient-evidence abstention. These synthetic test modifications were not written by the original paper authors.

---

## 2. Offline Bibliographic & Verification Excerpt Cache (`engine/cache/literature_cache.json`)

- `engine/cache/literature_cache.json` contains public bibliographic metadata (title, authors, publication date, OpenAlex citation count, and canonical `arXiv v1` URL) and short factual abstracts/experimental-setup quotations for 16 publicly posted preprints.
- Copyright in each underlying paper belongs to its respective authors. Note that while some arXiv preprints carry Creative Commons licenses (`CC BY 4.0`, `CC BY-SA`, etc.), others are posted under the [arXiv.org non-exclusive license to distribute](https://arxiv.org/licenses/nonexclusive-distrib/1.0/), which grants distribution rights to arXiv rather than a general downstream open-source license. Short abstracts and brief experimental passages in `engine/cache/literature_cache.json` are excluded from this repository's `MIT License` and are included solely as attributed scholarly quotations for non-commercial research, citation verification, and offline test reproducibility. Any copyright holder who wishes an excerpt removed or replaced with a link-only stub may open an issue for immediate removal.
