from flask import Flask, render_template

app = Flask(__name__)


@app.get("/")
def catalog():
    return render_template("catalog.html")


if __name__ == "__main__":
    app.run()
