import os

from app import create_app

app = create_app()

if __name__ == '__main__':
    print("--- Flask Server Starting ---")
    hf = os.getenv("HF_API_TOKEN") or os.getenv("HUGGINGFACE_API_TOKEN")
    print("HF_API_TOKEN / HUGGINGFACE_API_TOKEN:", "loaded" if hf else "NOT SET (create .env in project root)")
    app.run(debug=True)

