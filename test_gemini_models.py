import google.generativeai as genai
genai.configure(api_key="AIzaSyAh4Z1bIaDNNyvpX3DftT4tfwYtIzC6YmA")

print("✅ Listing models available for your key:\n")
for m in genai.list_models():
    if "generateContent" in m.supported_generation_methods:
        print(" -", m.name)
