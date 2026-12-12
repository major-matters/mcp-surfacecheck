Execute the Ideogram v2 Artwork Pipeline for Dead Drop Bureau:
1. Check if `IDEOGRAM_API_KEY` is set in the environment or if the `ideogram` MCP server is connected.
2. Run `python3 art_pipeline/generate_ideogram_assets.py --dry-run` first and report the validation/credit quote.
3. Run `python3 art_pipeline/generate_ideogram_assets.py` to generate, cache, and PSX/1-bit-fax quantize all 13 assets into `assets/generated/`.
4. Verify all output files exist in `assets/generated/` and wire their paths into `client_desk` (mugshots, seal, fax viewer) and `client_echo` (placard decals, wall/carpet materials).
