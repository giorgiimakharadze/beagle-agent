# Qwen3-8B from the official Qwen repo. The first run downloads about 5 GB, later runs use the cache.
# It fits on the 6 GB GPU (-ngl 99); if the server runs out of GPU memory, lower -ngl to 30.
# --jinja uses the tool-calling template inside the GGUF. --reasoning-budget 0 turns off thinking,
# so the 500-token answer limit is not spent on <think> text.
llama serve -hf Qwen/Qwen3-8B-GGUF:Q4_K_M --jinja --reasoning-budget 0 -c 8192 -ngl 99 -np 1 --port 8080
