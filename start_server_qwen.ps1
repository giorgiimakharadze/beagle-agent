# Qwen2.5-14B-Instruct from the official Qwen repo. The first run downloads about 9 GB, later runs use the cache.
# -ngl is how many layers go on the 6 GB GPU (the rest run from RAM, so it is slower). Start at 20; if the server
# runs out of GPU memory lower it, if there is spare VRAM raise it. --jinja uses the tool-calling template inside the GGUF.
llama serve -hf Qwen/Qwen2.5-14B-Instruct-GGUF:Q4_K_M --jinja -c 8192 -ngl 20 -np 1 --port 8080
