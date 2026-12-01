"""Development email simulation.

A real project would send an email. Here we just print it in the terminal
where uvicorn is running. Never put this output in your screenshots.
"""


def send_reset_email(to_email: str, token: str) -> None:
    print("\n" + "=" * 60)
    print("[DEV EMAIL - nothing was really sent]")
    print(f"To:      {to_email}")
    print("Subject: Reset your RailConnect password")
    print(f"Reset token (valid for a short time, works once): {token}")
    print("=" * 60 + "\n", flush=True)
