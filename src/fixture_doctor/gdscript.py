import re

# Consume comments and whole strings before recognizing call tokens.
TOKENS = re.compile(
    r"(?P<comment>\#[^\n]*)"
    + r"|(?P<triple>" + "|".join(
        quote * 3 + rf"(?:\\[\s\S]|(?!{quote * 3})[^\\])*?(?:{quote * 3}|\Z)"
        for quote in ("'", '"')
    ) + ")"
    + r"|(?P<string>" + "|".join(
        quote + rf"(?:\\[^\n]|[^{quote}\\\n])*{quote}" for quote in ("'", '"')
    ) + ")"
    + r"""|(?P<unfinished>['"][^\n]*)|(?P<word>\w+)|(?P<symbol>[^\s])"""
)


def script_declarations(lines):
    source = "\n".join(lines)
    tokens = []
    line = 1
    offset = 0
    for match in TOKENS.finditer(source):
        line += source.count("\n", offset, match.start())
        if match.lastgroup != "comment":
            tokens.append((match.lastgroup, match.group(), line))
        offset = match.start()

    for index, (kind, token, line) in enumerate(tokens):
        if kind != "word" or token not in {"load", "preload"}:
            continue
        if index and tokens[index - 1][1] in {".", "func"}:
            continue
        arguments = tokens[index + 1:index + 4]
        if not arguments or arguments[0][1] != "(":
            continue
        reference_type = f"gdscript.{token}"
        if len(arguments) == 3 and arguments[1][0] == "string" and arguments[2][1] == ")":
            yield line, arguments[1][1][1:-1], True, reference_type, None
        else:
            yield line, f"{token}(...)", False, reference_type, None
