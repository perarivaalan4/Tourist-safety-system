import os

from safora import create_app, register_cli

app = create_app()
register_cli(app)

if __name__ == "__main__":
    app.run(
        debug=False,
        host="127.0.0.1",
        port=int(os.environ.get("PORT", "5000")),
    )
