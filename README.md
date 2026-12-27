# PURIQ Markets

This repository builds the read-only market dashboard. Its [hosted Space](https://huggingface.co/spaces/SZLHOLDINGS/puriq-markets) has a separate release process. Verify the running source before relying on behavior documented here.

## Scope and data boundary

This non-clinical dashboard accepts no patient data. The public feed supplies ticker and hourly candle data. The model gate receives a BTC-USD price and annualized volatility in a fixed prompt. It accepts no positions, accounts, trading keys or user instructions. The example cases are frozen fixtures. No inference is performed on them.

## Limitations

The dashboard cannot establish an individual mandate or authorize a trade. A completed check describes one observation and can flag risk. An unavailable feed, missing authentication, an expired ticker or a malformed completion cannot produce a positive model result. Model identity in a response is a service claim. Operator approval, the actual model artifact and the deployed build need separate verification.

## Run the Linux x86-64 image

```bash
docker build -t puriq-markets .
docker run --rm --read-only -p 127.0.0.1:7860:7860 puriq-markets
```

The dashboard reads public market data and displays frozen assurance cases. It has no wallet, custody or order authority. The health endpoint checks the process only.

## Model gate

By default the app makes no inference requests. A valid market feed with an unavailable model returns `PARTIAL`. A missing or expired feed returns `UNAVAILABLE`. A measured response can still flag risk.

An approved deployment provides both `PURIQ_COMPUTE_HOST` (a DNS name only) and `PURIQ_COMPUTE_BEARER` (a dedicated runtime secret). Never put the token in the image or repository. The worker sends a single HTTPS POST to `/v1/chat/completions` on port 443. Redirects and proxy environment variables are disabled. The response must identify `nemotron3-nano-4b` and use the chat completions format. Only an unambiguous final assistant decision qualifies for a positive result.

`PURIQ_COMPUTE_PLANE_TIMEOUT_S` defaults to three seconds for the model call. Market retrieval has a separate timeout. Test with `python -m pytest -q` and `node tests/check_gate_coverage.cjs` using offline fixtures. A release requires separate verification against the approved service.

## Historical alignment record

- Text files mirrored from the Space tree: 18
- Skipped (binary or >256KB): Dockerfile. Binaries remain on the Space; nothing was fabricated to fill them.
- Alignment receipt: SZLHOLDINGS/wave-logs mesh/2026-12-08/ouroboros/github-wiring-lap/

## Original backing README (verbatim, preserved)

> # puriq-markets
> Backing repo for HF Space SZLHOLDINGS/puriq-markets (szl-holdings estate alignment, LAP133 fire)

## Space card (from the Space README)

---
title: Puriq Markets
emoji: 📊
colorFrom: yellow
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
license: apache-2.0
short_description: Read-only event-risk and forecast decision assurance.
---

<!-- SZL-ESTATE-CARD:v2:START -->
<p align="center"><a href="https://a-11-oy.com/"><img src="https://huggingface.co/spaces/SZLHOLDINGS/README/resolve/main/assets/estate-banner-v2.svg" alt="SZL Holdings — governed, receipted, verifiable" width="100%"></a></p>

**Control before action. Evidence after.**

[Product](https://a-11-oy.com) · [Proof](https://a11oy.net) · [GitHub](https://github.com/szl-holdings) · [HF org](https://huggingface.co/SZLHOLDINGS)
<!-- SZL-ESTATE-CARD:v2:END -->


# Puriq Markets
<!-- HOLO3D:v1 -->
## SZL Holo-Stats 3D

![SZL Holo-Stats 3D](assets/holo_stats_3d.svg)

*Live hub metrics, isometric holo render, geometrically non-overlapping, 2026-11-26T23:30Z. Receipts: SZLHOLDINGS/wave-logs mesh/2026-11-26/ouroboros/holo3d-cards/*

<p align="center"><img src="https://huggingface.co/spaces/SZLHOLDINGS/puriq-markets/resolve/main/holo/banner.svg" alt="SZL Holo Banner"></p>


Thin Hugging Face Space adapter for the A11oy Decision Integrity Kernel.

- Canonical source: [`szl-holdings/a11oy/verticals/puriq-markets`](https://github.com/szl-holdings/a11oy/tree/main/verticals/puriq-markets)
- Space id: `SZLHOLDINGS/puriq-markets`
- Kernel: `8.0.0` · schema `szl.decision-integrity-kernel/v8`
- Formula authority: **NONE**
- Λ: Conjecture 1 / `ADVISORY_CONJECTURAL`
- Initial visibility: **private**
- Status: **ROADMAP** until Hub runtime readback

Not a trading bot. No wallet, custody, or order authority.

This image evaluates frozen demonstration cases. It does not own product logic.
GitHub adapter pin: `szl-holdings/puriq-live`.

Packet 8 program digest `9f72a0a97cc99c52279cc7f75984d8df05b50b050385994208566582638786a2`.


---

## SZL estate showcase card

# puriq markets

A receipt-bearing dataset of the [SZL Holdings](https://huggingface.co/SZLHOLDINGS) estate: every artifact family carries its dated audit and source links.

- **Repo:** [SZLHOLDINGS/puriq-markets](https://huggingface.co/spaces/SZLHOLDINGS/puriq-markets)
- **Canonical source:** https://github.com/szl-holdings (org)

<p><img src="assets/szl-card/mesh-receipts.svg" alt="Receipt families" width="720" /></p>

<!-- szl:showcase-card v1 generated 2026-11-20T06:12:10Z by szl-holdings/estate-cards weaver v0.1.0 -->

<sub>Generated by the [estate-cards weaver](https://github.com/szl-holdings/estate-cards) (stdlib Python, deterministic SVG, KANCHAY palette). Numbers labeled MEASURED/REPORTED/UNKNOWN with capture time 2026-11-20T06:12:10Z UTC; verify at source. Card id e1cf64397f8b339e.</sub>
