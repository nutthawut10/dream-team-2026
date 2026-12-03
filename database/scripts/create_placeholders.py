from PIL import Image, ImageDraw, ImageFont
import os

def create_placeholder():
    img_dir = "static/images/auto_placeholders"
    if not os.path.exists(img_dir):
        os.makedirs(img_dir)
        
    # Create 3 variants
    colors = [('pink', 'Running'), ('lightblue', 'Cycling'), ('lightgreen', 'Gym')]
    
    for color, text in colors:
        img = Image.new('RGB', (800, 600), color=color)
        d = ImageDraw.Draw(img)
        # Just simple center text
        d.text((350, 300), text, fill="white")
        
        filename = f"{img_dir}/{text.lower()}.png"
        img.save(filename)
        print(f"Created {filename}")

    # Create default if distinct
    if not os.path.exists("static/images/default_workout.png"):
        img = Image.new('RGB', (800, 600), color='gray')
        d = ImageDraw.Draw(img)
        d.text((350, 300), "Default", fill="white")
        img.save("static/images/default_workout.png")
        print("Created default_workout.png")

try:
    create_placeholder()
except ImportError:
    print("PIL not installed, creating dummy files manually if needed or skipping.")
