"""
HCL Parser - the entry point for all Terraform config files.

Real Terraform uses a Go library called `hcl2`. Here we implement a
hand-written recursive descent parser that handles a realistic subset.

The two phases:
  1. Tokenize:  raw text -> list of Token objects
  2. Parse:     tokens   -> nested Python dicts (ParsedConfig)

ParsedConfig shape:
  {
    "variable": { "name": { "default": ..., "type": ... } },
    "locals":   { "key": value, ... },
    "resource": { "aws_vpc": { "main": { "cidr_block": "10.0.0.0/16", ... } } },
    "output":   { "name": { "value": ..., "description": ... } },
  }
"""

from dataclasses import dataclass
from typing import Any


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

@dataclass
class Token:
    type: str   # IDENT | STRING | NUMBER | BOOL | NULL | { } [ ] = , EOF
    value: Any
    line: int

    def __repr__(self):
        return f"Token({self.type}, {self.value!r}, line={self.line})"


class HCLSyntaxError(Exception):
    pass


# ---------------------------------------------------------------------------
# Tokenizer
# ---------------------------------------------------------------------------

def tokenize(text: str) -> list[Token]:
    """
    Walk the source character by character and produce a flat token list.
    This is the simplest possible approach and easy to debug.
    """
    tokens: list[Token] = []
    i = 0
    line = 1
    n = len(text)

    while i < n:
        c = text[i]

        # ── Whitespace (not newlines) ─────────────────────────────────────
        if c in " \t\r":
            i += 1
            continue

        if c == "\n":
            line += 1
            i += 1
            continue

        # ── Line comments  # ...  or  // ... ─────────────────────────────
        if c == "#" or (c == "/" and i + 1 < n and text[i + 1] == "/"):
            while i < n and text[i] != "\n":
                i += 1
            continue

        # ── Block comments  /* ... */ ─────────────────────────────────────
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i < n - 1 and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] == "\n":
                    line += 1
                i += 1
            i += 2
            continue

        # ── Quoted strings  "..."  (preserve ${} raw for interpolation) ───
        if c == '"':
            i += 1
            chars: list[str] = []
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n:
                    i += 1
                    esc = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}
                    chars.append(esc.get(text[i], text[i]))
                elif text[i] == "\n":
                    line += 1
                    chars.append("\n")
                else:
                    chars.append(text[i])
                i += 1
            if i >= n:
                raise HCLSyntaxError(f"Unterminated string at line {line}")
            i += 1  # closing "
            tokens.append(Token("STRING", "".join(chars), line))
            continue

        # ── Single-character symbols ──────────────────────────────────────
        sym_map = {
            "{": "LBRACE", "}": "RBRACE",
            "[": "LBRACKET", "]": "RBRACKET",
            "=": "EQUALS", ",": "COMMA",
        }
        if c in sym_map:
            tokens.append(Token(sym_map[c], c, line))
            i += 1
            continue

        # ── Numbers  (integer or float, optionally negative) ──────────────
        if c.isdigit() or (c == "-" and i + 1 < n and text[i + 1].isdigit()):
            j = i + 1
            while j < n and (text[j].isdigit() or text[j] == "."):
                j += 1
            raw = text[i:j]
            val = float(raw) if "." in raw else int(raw)
            tokens.append(Token("NUMBER", val, line))
            i = j
            continue

        # ── Identifiers and keywords ──────────────────────────────────────
        # HCL identifiers: start with letter or _, then alphanumeric, _, -
        if c.isalpha() or c == "_":
            j = i
            while j < n and (text[j].isalnum() or text[j] in "_-"):
                j += 1
            word = text[i:j]
            if word == "true":
                tokens.append(Token("BOOL", True, line))
            elif word == "false":
                tokens.append(Token("BOOL", False, line))
            elif word == "null":
                tokens.append(Token("NULL", None, line))
            else:
                tokens.append(Token("IDENT", word, line))
            i = j
            continue

        raise HCLSyntaxError(f"Unexpected character {c!r} at line {line}")

    tokens.append(Token("EOF", None, line))
    return tokens


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

class HCLParser:
    """
    Recursive descent parser.

    Grammar (simplified):
        config       := block* EOF
        block        := IDENT label* body
        label        := STRING | IDENT
        body         := LBRACE stmt* RBRACE
        stmt         := IDENT EQUALS value          (attribute assignment)
                      | IDENT label* body            (nested block)
        value        := STRING | NUMBER | BOOL | NULL | list | map
        list         := LBRACKET (value (COMMA value)*)? RBRACKET
        map          := LBRACE (IDENT EQUALS value)* RBRACE

    The distinction between an assignment and a nested block:
        IDENT followed by EQUALS  ->  assignment
        IDENT followed by anything else  ->  nested block (collect labels, parse body)
    """

    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    # ── Token navigation ──────────────────────────────────────────────────

    def peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx < len(self.tokens):
            return self.tokens[idx]
        return self.tokens[-1]  # EOF

    def consume(self, expected_type: str | None = None) -> Token:
        tok = self.tokens[self.pos]
        if expected_type and tok.type != expected_type:
            raise HCLSyntaxError(
                f"Expected {expected_type} but got {tok.type} ({tok.value!r}) at line {tok.line}"
            )
        self.pos += 1
        return tok

    # ── Top-level ─────────────────────────────────────────────────────────

    def parse(self) -> dict:
        """
        Parse all blocks and return the merged config dict.
        """
        config: dict = {}

        while self.peek().type != "EOF":
            self._parse_top_block(config)

        return config

    def _parse_top_block(self, config: dict) -> None:
        """
        Parse one top-level block like:
            resource "aws_vpc" "main" { ... }
            variable "region" { ... }
            locals { ... }

        The way we store them:
            resource -> config["resource"]["aws_vpc"]["main"] = body_dict
            variable -> config["variable"]["region"] = body_dict
            locals   -> config["locals"] = body_dict   (merged directly)
        """
        block_type = self.consume("IDENT").value

        # Collect labels (STRING or IDENT tokens before the opening brace)
        labels: list[str] = []
        while self.peek().type in ("STRING", "IDENT") and self.peek(1).type in ("LBRACE", "STRING", "IDENT"):
            labels.append(self.consume().value)

        # Last label check: if next after potential label is LBRACE, consume it
        if self.peek().type in ("STRING", "IDENT") and self.peek(1).type == "LBRACE":
            labels.append(self.consume().value)
        elif self.peek().type in ("STRING", "IDENT") and self.peek(1).type not in ("LBRACE", "STRING", "IDENT"):
            # single remaining label
            labels.append(self.consume().value)

        body = self._parse_body()

        # ── Merge into config ─────────────────────────────────────────────
        if block_type == "locals":
            # locals { key = value } -> config["locals"]["key"] = value
            config.setdefault("locals", {}).update(body)

        elif len(labels) == 0:
            # e.g. terraform { required_version = "..." }
            config.setdefault(block_type, {}).update(body)

        elif len(labels) == 1:
            # e.g. variable "region" { default = "us-east-1" }
            config.setdefault(block_type, {})[labels[0]] = body

        elif len(labels) == 2:
            # e.g. resource "aws_vpc" "main" { ... }
            config.setdefault(block_type, {}).setdefault(labels[0], {})[labels[1]] = body

        else:
            # 3+ labels: rare, just nest deeply
            d = config.setdefault(block_type, {})
            for lbl in labels[:-1]:
                d = d.setdefault(lbl, {})
            d[labels[-1]] = body

    def _parse_body(self) -> dict:
        """
        Parse the content between { and }.
        Returns a dict of attributes and nested blocks.
        """
        self.consume("LBRACE")
        result: dict = {}

        while self.peek().type != "RBRACE":
            if self.peek().type == "EOF":
                raise HCLSyntaxError("Unexpected EOF inside block body")

            name = self.consume("IDENT").value

            if self.peek().type == "EQUALS":
                # Attribute assignment:  name = value
                self.consume("EQUALS")
                value = self._parse_value()
                result[name] = value

            else:
                # Nested block:  name "label"? { ... }
                # Collect optional labels
                labels: list[str] = []
                while self.peek().type in ("STRING", "IDENT") and self.peek(1).type not in ("EQUALS",):
                    if self.peek(1).type in ("LBRACE", "STRING", "IDENT"):
                        labels.append(self.consume().value)
                    elif self.peek().type in ("STRING", "IDENT") and self.peek(1).type == "LBRACE":
                        labels.append(self.consume().value)
                        break
                    else:
                        break

                nested_body = self._parse_body()

                # Nested blocks with the same name are collected as a list
                # (e.g. multiple "ingress" blocks in a security group)
                if name in result:
                    existing = result[name]
                    if isinstance(existing, list):
                        existing.append(nested_body)
                    else:
                        result[name] = [existing, nested_body]
                else:
                    result[name] = nested_body

        self.consume("RBRACE")
        return result

    def _parse_value(self) -> Any:
        tok = self.peek()

        if tok.type == "STRING":
            self.consume()
            return tok.value

        if tok.type in ("NUMBER", "BOOL", "NULL"):
            self.consume()
            return tok.value

        if tok.type == "LBRACKET":
            return self._parse_list()

        if tok.type == "LBRACE":
            return self._parse_map()

        if tok.type == "IDENT":
            # Bare identifier as value (e.g. a reference like var.region)
            self.consume()
            return tok.value

        raise HCLSyntaxError(
            f"Expected a value but got {tok.type} ({tok.value!r}) at line {tok.line}"
        )

    def _parse_list(self) -> list:
        self.consume("LBRACKET")
        items = []
        while self.peek().type != "RBRACKET":
            if self.peek().type == "EOF":
                raise HCLSyntaxError("Unexpected EOF inside list")
            items.append(self._parse_value())
            if self.peek().type == "COMMA":
                self.consume("COMMA")
        self.consume("RBRACKET")
        return items

    def _parse_map(self) -> dict:
        self.consume("LBRACE")
        d: dict = {}
        while self.peek().type != "RBRACE":
            if self.peek().type == "EOF":
                raise HCLSyntaxError("Unexpected EOF inside map")
            # Map keys can be IDENT or STRING
            if self.peek().type not in ("IDENT", "STRING"):
                raise HCLSyntaxError(
                    f"Expected map key at line {self.peek().line}, got {self.peek().type}"
                )
            key = self.consume().value
            self.consume("EQUALS")
            val = self._parse_value()
            d[key] = val
            # Optional trailing comma
            if self.peek().type == "COMMA":
                self.consume("COMMA")
        self.consume("RBRACE")
        return d


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def parse_file(path: str) -> dict:
    """Parse a single .tf file and return the config dict."""
    with open(path) as f:
        text = f.read()
    tokens = tokenize(text)
    return HCLParser(tokens).parse()


def parse_directory(directory: str) -> dict:
    """
    Parse all *.tf files in a directory and merge them into one config dict.
    This is what `terraform plan` does - it reads every .tf file in the
    working directory and merges them together.
    """
    import os
    import glob

    merged: dict = {}
    tf_files = sorted(glob.glob(os.path.join(directory, "*.tf")))

    if not tf_files:
        raise FileNotFoundError(f"No .tf files found in {directory}")

    for path in tf_files:
        file_config = parse_file(path)
        _deep_merge(merged, file_config)

    return merged


def _deep_merge(base: dict, override: dict) -> None:
    """Merge override into base in-place, combining nested dicts."""
    for key, val in override.items():
        if key in base and isinstance(base[key], dict) and isinstance(val, dict):
            _deep_merge(base[key], val)
        else:
            base[key] = val
