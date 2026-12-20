import subprocess
from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()
client = Anthropic()

MODEL = "claude-sonnet-5-5"  # or claude-sonnet-4-5 if that's what your account exposes
MAX_TOKENS = 1024
SYSTEM = "You are a helpful assistant with access to the user's local terminal via the bash tool. Use it when useful."

tools = [
    {
        "type": "bash_20250124",
        "name": "bash",
    }
]

MESSAGES = []


def run_bash(command: str) -> str:
    """Execute a bash command locally and return combined output."""
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=600,
        )
        output = result.stdout + result.stderr
        return output if output else "(no output)"
    except subprocess.TimeoutExpired:
        return "(command timed out after 600s)"
    except Exception as e:
        return f"(error running command: {e})"


def ask(user_input: str) -> str:
    MESSAGES.append({"role": "user", "content": user_input})

    while True:
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            tools=tools,
            messages=MESSAGES,
        )

        # Add the assistant turn (may contain text and/or tool_use blocks)
        MESSAGES.append({"role": "assistant", "content": response.content})

        # If the model is done, return any text
        if response.stop_reason != "tool_use":
            text = "".join(
                block.text for block in response.content if block.type == "text"
            )
            return text

        # Otherwise, execute each requested tool call and send results back
        tool_results = []
        for block in response.content:
            if block.type == "tool_use":
                command = block.input.get("command", "")
                if not isinstance(command, str):
                    command = ""
                print(f"\n[bash] {command}")
                output = run_bash(command)
                print(f"[output]\n{output}\n")
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                    }
                )

        MESSAGES.append({"role": "user", "content": tool_results})


if __name__ == "__main__":
    while True:
        user_input = input("Enter text: ")
        if not user_input.strip():
            continue
        reply = ask(user_input)
        print(reply)