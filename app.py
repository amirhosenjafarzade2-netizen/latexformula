import streamlit as st
import sympy as sp
from sympy.parsing.sympy_parser import (
    parse_expr, standard_transformations, implicit_multiplication_application, convert_xor
)
from functools import partial
import base64
import html
import json
import re
from io import BytesIO
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import streamlit.components.v1 as components

# --- Page Configuration ---
st.set_page_config(
    page_title="Formula ↔ LaTeX Converter",
    page_icon="📐",
    layout="wide",
    initial_sidebar_state="expanded"
)

# --- Initialize session state ---
_defaults = {
    "formula": "", "latex": "", "cursor_pos": 0, "latex_edited": False,
    "history": [], "favorites": [], "theme": "light", "font_size": 20,
    "show_help": False, "auto_render": True,
}
for _k, _v in _defaults.items():
    if _k not in st.session_state:
        st.session_state[_k] = _v

# =====================================================================
#  SYMBOL TABLES
# =====================================================================

# (unicode char, ascii name, latex)
GREEK = [
    ("α", "alpha", r"\alpha"), ("β", "beta", r"\beta"), ("γ", "gamma", r"\gamma"), ("Γ", "Gamma", r"\Gamma"),
    ("δ", "delta", r"\delta"), ("Δ", "Delta", r"\Delta"), ("ε", "epsilon", r"\epsilon"),
    ("ϵ", "varepsilon", r"\varepsilon"), ("ζ", "zeta", r"\zeta"), ("η", "eta", r"\eta"),
    ("θ", "theta", r"\theta"), ("ϑ", "vartheta", r"\vartheta"), ("Θ", "Theta", r"\Theta"),
    ("ι", "iota", r"\iota"), ("κ", "kappa", r"\kappa"), ("ϰ", "varkappa", r"\varkappa"),
    ("λ", "lambda", r"\lambda"), ("Λ", "Lambda", r"\Lambda"), ("μ", "mu", r"\mu"), ("ν", "nu", r"\nu"),
    ("ξ", "xi", r"\xi"), ("Ξ", "Xi", r"\Xi"), ("π", "pi", r"\pi"), ("Π", "Pi", r"\Pi"),
    ("ρ", "rho", r"\rho"), ("ϱ", "varrho", r"\varrho"), ("σ", "sigma", r"\sigma"),
    ("ς", "varsigma", r"\varsigma"), ("Σ", "Sigma", r"\Sigma"), ("τ", "tau", r"\tau"),
    ("υ", "upsilon", r"\upsilon"), ("Υ", "Upsilon", r"\Upsilon"), ("φ", "phi", r"\phi"),
    ("ϕ", "varphi", r"\varphi"), ("Φ", "Phi", r"\Phi"), ("χ", "chi", r"\chi"), ("ψ", "psi", r"\psi"),
    ("Ψ", "Psi", r"\Psi"), ("ω", "omega", r"\omega"), ("Ω", "Omega", r"\Omega"),
]
SHEAR_RATE = ("γ̇", "shear_rate", r"\dot{\gamma}")


def _ident(name):
    return "GRK" + name.replace("_", "") + "X"


GREEK_CHAR_IDENT = {ch: _ident(name) for ch, name, _ in GREEK}
GREEK_WORD_IDENT = {name: _ident(name) for _, name, _ in GREEK if name != "pi"}
GREEK_WORD_IDENT[SHEAR_RATE[1]] = _ident(SHEAR_RATE[1])

GREEK_CHAR_RE = re.compile(
    r"(?<!_)([" + "".join(ch for ch, _, _ in GREEK) + r"])(_[A-Za-z0-9]+)?"
)
_words = sorted(GREEK_WORD_IDENT, key=len, reverse=True)
GREEK_WORD_RE = re.compile(
    r"(?<![A-Za-z0-9_])(" + "|".join(_words) + r")(_[A-Za-z0-9]+)?(?![A-Za-z0-9])"
)

# Symbols that are relations (split an expression at top level)
RELATIONS = {
    "=": "=", "≠": r"\ne", "≈": r"\approx", "≤": r"\le", "≥": r"\ge", "<": "<", ">": ">",
    "≡": r"\equiv", "∝": r"\propto", "≪": r"\ll", "≫": r"\gg", "∼": r"\sim", "≅": r"\cong",
    "≃": r"\simeq", "→": r"\to", "←": r"\leftarrow", "↔": r"\leftrightarrow", "⇒": r"\Rightarrow",
    "⇐": r"\Leftarrow", "⇔": r"\Leftrightarrow", "↦": r"\mapsto", "∈": r"\in", "∉": r"\notin",
    "∋": r"\ni", "⊂": r"\subset", "⊆": r"\subseteq", "⊃": r"\supset", "⊇": r"\supseteq",
    "⊥": r"\perp", "∥": r"\parallel", "≺": r"\prec", "≻": r"\succ", "⊢": r"\vdash", "⊨": r"\models",
}
# Symbols that behave like operators / plain symbols inside an expression
OPERATORS = {
    "×": r"\times", "⋅": r"\cdot", "·": r"\cdot", "÷": r"\div", "∘": r"\circ", "⊗": r"\otimes",
    "⊕": r"\oplus", "⊖": r"\ominus", "⊙": r"\odot", "∪": r"\cup", "∩": r"\cap", "∖": r"\setminus",
    "∧": r"\wedge", "∨": r"\vee", "¬": r"\neg", "∀": r"\forall", "∃": r"\exists", "∄": r"\nexists",
    "∅": r"\emptyset", "∂": r"\partial", "∇": r"\nabla", "∠": r"\angle", "∴": r"\therefore",
    "∵": r"\because", "ℏ": r"\hbar", "ℓ": r"\ell", "ℵ": r"\aleph", "ℝ": r"\mathbb{R}",
    "ℕ": r"\mathbb{N}", "ℤ": r"\mathbb{Z}", "ℚ": r"\mathbb{Q}", "ℂ": r"\mathbb{C}", "°": r"\degree",
    "′": "'", "″": "''", "†": r"\dagger", "⋯": r"\cdots", "…": r"\ldots", "⋮": r"\vdots",
    "⋱": r"\ddots", "⊤": r"\top", "∗": r"\ast", "∙": r"\bullet",
}
ALL_SYMBOLS = {**RELATIONS, **OPERATORS}
SYMBOL_IDENT = {ch: f"SYM{ord(ch)}X" for ch in ALL_SYMBOLS}
SYMBOL_RE = re.compile("[" + re.escape("".join(ALL_SYMBOLS)) + "]")

# Multi-character ASCII shortcuts -> single symbol
MULTI_CHAR = [("<=>", "⇔"), ("<->", "↔"), ("<=", "≤"), (">=", "≥"), ("=>", "⇒"), ("->", "→"),
              ("!=", "≠"), ("==", "="), ("+-", "±"), ("-+", "∓"), ("~=", "≈"), ("<<", "≪"), (">>", "≫")]

SUP_SUB = str.maketrans({
    "⁰": "^0", "¹": "^1", "²": "^2", "³": "^3", "⁴": "^4", "⁵": "^5", "⁶": "^6", "⁷": "^7",
    "⁸": "^8", "⁹": "^9", "₀": "_0", "₁": "_1", "₂": "_2", "₃": "_3", "₄": "_4", "₅": "_5",
    "₆": "_6", "₇": "_7", "₈": "_8", "₉": "_9", "−": "-", "µ": "μ",
})

# =====================================================================
#  CUSTOM (NEVER-EVALUATED) FUNCTIONS WITH THEIR OWN LATEX
# =====================================================================

def _p(printer, x):
    return printer._print(x)


def _tex_function(name, formatter):
    def _latex(self, printer, *args, **kwargs):
        return formatter(printer, self.args)
    return type(name, (sp.Function,), {"_latex": _latex})


def _wrap_if_needed(printer, x):
    s = _p(printer, x)
    return s if (x.is_Symbol or x.is_Number) else r"\left(" + s + r"\right)"


def _log_fmt(pr, a):
    if len(a) >= 2:
        return rf"\log_{{{_p(pr, a[1])}}}\left({_p(pr, a[0])}\right)"
    return rf"\log\left({_p(pr, a[0])}\right)"


def _partial_fmt(pr, a):
    rest, den, total, i = list(a[1:]), "", 0, 0
    while i < len(rest):
        n = 1
        v = _p(pr, rest[i])
        if i + 1 < len(rest) and rest[i + 1].is_Integer:
            n = int(rest[i + 1])
            i += 1
        den += rf"\partial {v}" + (f"^{{{n}}}" if n > 1 else "") + " "
        total += n
        i += 1
    num = r"\partial" + (f"^{{{total}}}" if total > 1 else "")
    return rf"\frac{{{num} {_p(pr, a[0])}}}{{{den.strip()}}}"


def _multi_integral(cmd):
    def fmt(pr, a):
        domain, variables = None, []
        for x in a[1:]:
            if type(x).__name__ == "Domain":
                domain = x.args[0]
            else:
                variables.append(x)
        sub = f"_{{{_p(pr, domain)}}}" if domain is not None else ""
        diffs = " ".join(r"\, d" + _p(pr, v) for v in variables)
        return f"{cmd}{sub} {_p(pr, a[0])} {diffs}".strip()
    return fmt


def _accent(cmd):
    return lambda pr, a: rf"{cmd}{{{_p(pr, a[0])}}}"


TEX_FUNCS = {
    "abs": lambda pr, a: rf"\left|{_p(pr, a[0])}\right|",
    "norm": lambda pr, a: rf"\left\lVert {_p(pr, a[0])} \right\rVert",
    "floor": lambda pr, a: rf"\left\lfloor {_p(pr, a[0])} \right\rfloor",
    "ceiling": lambda pr, a: rf"\left\lceil {_p(pr, a[0])} \right\rceil",
    "ceil": lambda pr, a: rf"\left\lceil {_p(pr, a[0])} \right\rceil",
    "ln": lambda pr, a: rf"\ln\left({_p(pr, a[0])}\right)",
    "log": _log_fmt,
    "exp": lambda pr, a: rf"\exp\left({_p(pr, a[0])}\right)",
    "cbrt": lambda pr, a: rf"\sqrt[3]{{{_p(pr, a[0])}}}",
    "root": lambda pr, a: rf"\sqrt[{_p(pr, a[1])}]{{{_p(pr, a[0])}}}",
    "factorial": lambda pr, a: _wrap_if_needed(pr, a[0]) + "!",
    "binom": lambda pr, a: rf"\binom{{{_p(pr, a[0])}}}{{{_p(pr, a[1])}}}",
    "Partial": _partial_fmt,
    "Domain": lambda pr, a: _p(pr, a[0]),
    "Iint": _multi_integral(r"\iint"),
    "Iiint": _multi_integral(r"\iiint"),
    "Oint": _multi_integral(r"\oint"),
    "Oiint": _multi_integral(r"\oiint"),
    "Oiiint": _multi_integral(r"\oiiint"),
    "vec": _accent(r"\vec"), "hat": _accent(r"\hat"), "bar": _accent(r"\bar"),
    "dot": _accent(r"\dot"), "ddot": _accent(r"\ddot"), "tilde": _accent(r"\tilde"),
    "overline": _accent(r"\overline"), "underline": _accent(r"\underline"),
    "mathbf": _accent(r"\mathbf"), "mathbb": _accent(r"\mathbb"),
    "mathcal": _accent(r"\mathcal"), "mathrm": _accent(r"\mathrm"),
}
TEX_CLASSES = {name: _tex_function(name, fmt) for name, fmt in TEX_FUNCS.items()}


class RawSymbol(sp.Symbol):
    """Symbol printed exactly as its name (stops SymPy treating '\\cdot' as a 'dot' modifier)."""
    def _latex(self, printer, *args, **kwargs):
        return self.name


def _no_eval(fn):
    def wrapper(*args, **kwargs):
        kwargs["evaluate"] = False
        return fn(*args, **kwargs)
    return wrapper


def _limit(f, x, x0, direction="+-"):
    return sp.Limit(f, x, x0, direction)


SYMPY_FUNCS = {
    "sqrt": sp.sqrt, "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "cot": sp.cot, "sec": sp.sec,
    "csc": sp.csc, "asin": sp.asin, "acos": sp.acos, "atan": sp.atan, "acot": sp.acot,
    "asec": sp.asec, "acsc": sp.acsc, "arcsin": sp.asin, "arccos": sp.acos, "arctan": sp.atan,
    "arccot": sp.acot, "arcsec": sp.asec, "arccsc": sp.acsc, "sinh": sp.sinh, "cosh": sp.cosh,
    "tanh": sp.tanh, "coth": sp.coth, "sech": sp.sech, "csch": sp.csch,
}
NAMED_SYMBOLS = {
    "porosity": r"\phi", "permeability": r"\kappa", "viscosity": r"\mu", "density": r"\rho",
    "degree": r"\degree",
}


def build_local_dict(prepared):
    ld = {"e": sp.E, "I": sp.I, "pi": sp.pi, "oo": sp.oo}
    # single capital letters that would otherwise clash with SymPy names
    for letter in "ENOQS":
        ld[letter] = sp.Symbol(letter)
    for name, fn in SYMPY_FUNCS.items():
        ld[name] = _no_eval(fn)
    ld.update({"Sum": sp.Sum, "Product": sp.Product, "Integral": sp.Integral,
               "Derivative": sp.Derivative, "Limit": _limit})
    ld.update(TEX_CLASSES)
    # symbols
    for ch, name, latex in GREEK:
        sym = sp.pi if name == "pi" else sp.Symbol(latex)
        ld[_ident(name)] = sym
        if name not in ("pi", "lambda"):
            ld[name] = sym
    ld[_ident(SHEAR_RATE[1])] = sp.Symbol(SHEAR_RATE[2])
    for name, latex in NAMED_SYMBOLS.items():
        ld[name] = sp.Symbol(latex)
    for ch, latex in ALL_SYMBOLS.items():
        ld[SYMBOL_IDENT[ch]] = RawSymbol(latex)
    ld["SYMPMX"] = RawSymbol(r"\pm")
    ld["SYMMPX"] = RawSymbol(r"\mp")
    # common function names: f(x), g(x, y), u(x, t) stay function notation, not f*(x)
    for name in set(re.findall(r"(?<![A-Za-z0-9_])([fgFGu])\s*\(", prepared)):
        ld[name] = sp.Function(name)
    # names like P1, q2 -> keep as one symbol (printed as P_{1})
    for name in set(re.findall(r"\b[A-Za-z]+[0-9]+\b", prepared)):
        ld.setdefault(name, sp.Symbol(name))
    # subscripted names: x_1, k_rw, sigma_y ...
    for base, sub in set(re.findall(r"\b([A-Za-z][A-Za-z0-9]*)_([A-Za-z0-9]+)\b", prepared)):
        full = f"{base}_{sub}"
        if full in ld:
            continue
        b = ld.get(base)
        base_name = b.name if isinstance(b, sp.Symbol) else base
        ld[full] = sp.Symbol(f"{base_name}_{sub}")
    return ld


# =====================================================================
#  PARSING / CONVERSION
# =====================================================================

TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)


def looks_like_latex(s):
    return bool(re.search(r"\\[A-Za-z]+", s))


def normalize_formula(s):
    s = s.strip().translate(SUP_SUB)
    for a, b in MULTI_CHAR:
        s = s.replace(a, b)
    return s.replace("∞", " oo ")


def split_relations(s):
    parts, ops, cur, depth = [], [], [], 0
    for ch in s:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if depth == 0 and ch in RELATIONS:
            parts.append("".join(cur))
            ops.append(ch)
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts, ops


def prepare_part(s):
    s = s.replace(SHEAR_RATE[0], " " + _ident(SHEAR_RATE[1]) + " ")
    s = s.replace("±", " + SYMPMX * ").replace("∓", " + SYMMPX * ")
    s = GREEK_CHAR_RE.sub(lambda m: f" {GREEK_CHAR_IDENT[m.group(1)]}{m.group(2) or ''} ", s)
    s = GREEK_WORD_RE.sub(lambda m: f" {GREEK_WORD_IDENT[m.group(1)]}{m.group(2) or ''} ", s)
    s = SYMBOL_RE.sub(lambda m: f" {SYMBOL_IDENT[m.group(0)]} ", s)
    return s.replace("^", "**")


def expr_to_sympy(part, evaluate=False):
    prepared = prepare_part(part)
    if not prepared.strip():
        raise ValueError("Missing expression.")
    ld = build_local_dict(prepared)
    expr = parse_expr(prepared, local_dict=ld, transformations=TRANSFORMS, evaluate=evaluate)
    if (isinstance(expr, tuple) and expr and all(isinstance(r, tuple) for r in expr)
            and len({len(r) for r in expr}) == 1):
        expr = sp.Matrix([list(r) for r in expr])
    return expr


def expr_to_latex(part):
    expr = expr_to_sympy(part, evaluate=False)          # evaluate=False -> keep input as typed
    out = sp.latex(expr, order="none", inv_trig_style="full")   # order='none' -> keep typed order
    # SymPy keeps the hidden "1" of an unevaluated 1/x: "1 \frac{1}{x}" -> "\frac{1}{x}"
    out = re.sub(r"(?<![\w}{.])1 (?:\\cdot )?(?=\\frac\{1\}\{)", "", out)
    out = re.sub(r"\+\s*\\pm(?![A-Za-z])", lambda m: r"\pm", out)
    out = re.sub(r"\+\s*\\mp(?![A-Za-z])", lambda m: r"\mp", out)
    return out


def formula_to_latex(formula):
    parts, ops = split_relations(normalize_formula(formula))
    if any(not p.strip() for p in parts):
        raise ValueError("Missing expression next to a relation symbol (=, <, ≤ ...).")
    out = expr_to_latex(parts[0])
    for op, part in zip(ops, parts[1:]):
        out += f" {RELATIONS[op]} {expr_to_latex(part)}"
    return out


REVERSE_GREEK = sorted(((latex, ch) for ch, name, latex in GREEK if name != "pi"),
                       key=lambda kv: -len(kv[0]))


def sympy_to_formula_string(expr):
    out = str(expr).replace("**", "^")
    out = out.replace(SHEAR_RATE[2], SHEAR_RATE[0])
    for latex, ch in REVERSE_GREEK:
        out = out.replace(latex, ch)
    return out


# --- Helper: Validate formula ---
def is_valid_formula(formula):
    f = formula.strip()
    if not f:
        return False, "Formula is empty."
    if f[-1] in "+-*/^_,±∓" or f[-1] in RELATIONS:
        return False, "Formula ends with an incomplete operator."
    for o, c in (("(", ")"), ("[", "]")):
        if f.count(o) != f.count(c):
            return False, f"Unbalanced brackets ({f.count(o)} '{o}', {f.count(c)} '{c}')."
    return True, ""


# =====================================================================
#  STATE CALLBACKS
# =====================================================================

def insert_at_cursor(text):
    """Insert text at the cursor. A '|' in the text marks where the cursor should land."""
    pos = min(st.session_state.cursor_pos, len(st.session_state.formula))
    formula = st.session_state.formula
    if "|" in text:
        before, after = text.split("|", 1)
        st.session_state.formula = formula[:pos] + before + after + formula[pos:]
        st.session_state.cursor_pos = pos + len(before)
    else:
        st.session_state.formula = formula[:pos] + text + formula[pos:]
        st.session_state.cursor_pos = pos + len(text)
    st.session_state.latex_edited = False
    if st.session_state.auto_render:
        update_latex()


def update_cursor_pos():
    try:
        st.session_state.cursor_pos = len(st.session_state.formula)
    except Exception:
        st.session_state.cursor_pos = 0


def update_formula_and_cursor():
    update_cursor_pos()
    st.session_state.latex_edited = False
    if st.session_state.auto_render:
        update_latex()


def clear_formula():
    st.session_state.formula = ""
    st.session_state.latex = ""
    st.session_state.cursor_pos = 0
    st.session_state.latex_edited = False


def backspace_formula():
    if st.session_state.formula:
        st.session_state.formula = st.session_state.formula[:-1]
        st.session_state.cursor_pos = len(st.session_state.formula)
        if st.session_state.auto_render:
            update_latex()


def add_to_favorites():
    if st.session_state.formula and st.session_state.latex:
        if not st.session_state.latex.startswith("Invalid"):
            favorite = {"formula": st.session_state.formula, "latex": st.session_state.latex,
                        "name": st.session_state.formula[:40]}
            if favorite not in st.session_state.favorites:
                st.session_state.favorites.append(favorite)
                st.success("Added to favorites! ⭐")


def export_history():
    if st.session_state.history:
        return json.dumps([{"formula": f, "latex": l} for f, l in st.session_state.history], indent=2)
    return None


def import_history(json_str):
    try:
        data = json.loads(json_str)
        for item in data:
            if "formula" in item and "latex" in item:
                if (item["formula"], item["latex"]) not in st.session_state.history:
                    st.session_state.history.append((item["formula"], item["latex"]))
        st.success(f"Imported {len(data)} formulas!")
    except Exception:
        st.error("Invalid JSON format")


def update_latex():
    """Formula field -> LaTeX field."""
    formula = st.session_state.formula.strip()
    if formula and looks_like_latex(formula):
        st.session_state.latex = formula     # user typed LaTeX directly
        st.session_state.latex_edited = False
        return
    valid, error_msg = is_valid_formula(formula)
    if not valid:
        st.session_state.latex = f"Invalid formula: {error_msg}"
        return
    try:
        latex_str = formula_to_latex(formula)
        st.session_state.latex = latex_str
        st.session_state.latex_edited = False
        if st.session_state.formula not in [h[0] for h in st.session_state.history]:
            st.session_state.history.insert(0, (st.session_state.formula, latex_str))
            st.session_state.history = st.session_state.history[:20]
    except Exception as e:
        st.session_state.latex = f"Invalid formula: {str(e)}"


def update_from_latex():
    """LaTeX field edited directly by the user."""
    st.session_state.latex_edited = True
    latex_str = st.session_state.latex.strip()
    if not latex_str:
        return
    if latex_str.count("{") != latex_str.count("}"):
        st.session_state.latex = "Invalid LaTeX: unbalanced braces"


# =====================================================================
#  IMAGE RENDERING
# =====================================================================

def latex_to_image(latex_str, font_size=20, bg_color='white', text_color='black'):
    try:
        fig, ax = plt.subplots(figsize=(1, 1))
        ax.axis('off')
        text = ax.text(0.5, 0.5, f'${latex_str}$', fontsize=font_size,
                       ha='center', va='center', color=text_color)
        fig.canvas.draw()
        bbox = text.get_window_extent(renderer=fig.canvas.get_renderer())
        dpi = fig.dpi
        width_inches = (bbox.width / dpi) + 0.5
        height_inches = (bbox.height / dpi) + 0.3
        plt.close(fig)

        fig = plt.figure(figsize=(width_inches, height_inches), facecolor=bg_color)
        ax = fig.add_axes([0, 0, 1, 1])
        ax.axis('off')
        ax.text(0.5, 0.5, f'${latex_str}$', fontsize=font_size, ha='center', va='center', color=text_color)
        buf = BytesIO()
        plt.savefig(buf, format='png', dpi=200, bbox_inches='tight', pad_inches=0.1, facecolor=bg_color)
        plt.close(fig)
        buf.seek(0)
        return base64.b64encode(buf.read()).decode()
    except Exception:
        plt.close('all')
        return None


# =====================================================================
#  TRANSFORM TOOLS (explicit user actions - these DO calculate)
# =====================================================================

def _apply_transform(fn, done_msg):
    try:
        formula = st.session_state.formula.strip()
        if not formula:
            raise ValueError("Formula is empty.")
        parts, ops = split_relations(normalize_formula(formula))
        new_parts = [sympy_to_formula_string(fn(expr_to_sympy(p, evaluate=True))) for p in parts]
        st.session_state.formula = new_parts[0] + "".join(f" {op} {p}" for op, p in zip(ops, new_parts[1:]))
        update_formula_and_cursor()
        st.success(done_msg)
    except Exception as e:
        st.error(f"Cannot transform: {str(e)}")


def simplify_expression():
    _apply_transform(sp.simplify, "Expression simplified!")


def expand_expression():
    _apply_transform(sp.expand, "Expression expanded!")


def factor_expression():
    _apply_transform(sp.factor, "Expression factored!")


# --- Custom CSS ---
st.markdown("""
    <style>
    .stTabs [data-baseweb="tab"] { font-size: 16px; padding: 10px 20px; font-weight: 600; }
    .stTabs [data-baseweb="tab-highlight"] { background-color: #0f80c1; }
    .stButton button { transition: all 0.3s ease; }
    .stButton button:hover { transform: translateY(-2px); box-shadow: 0 4px 8px rgba(0,0,0,0.2); }
    @media (max-width: 768px) { .stColumns > div { min-width: 100% !important; } }
    </style>
""", unsafe_allow_html=True)

# =====================================================================
#  UI
# =====================================================================
st.title("📐 Formula ↔ LaTeX Converter")

col_top1, col_top2, col_top3, col_top4 = st.columns([3, 1, 1, 1])
with col_top1:
    st.markdown("**Transform mathematical formulas into beautiful LaTeX** — exactly as you type them")
with col_top2:
    st.session_state.auto_render = st.checkbox("Auto-render", value=st.session_state.auto_render,
                                                help="Automatically render as you type")
with col_top3:
    st.session_state.font_size = st.selectbox("Font Size", [16, 18, 20, 22, 24, 28],
                                              index=2, help="Adjust output font size")
with col_top4:
    if st.button("❓ Help", use_container_width=True):
        st.session_state.show_help = not st.session_state.show_help

if st.session_state.show_help:
    with st.expander("📖 How to Use", expanded=True):
        st.markdown("""
        ### Quick Start Guide

        **Your input is never calculated.** `sin(0) + 2` stays `sin(0) + 2`, and factors/terms
        keep the order you typed them (`k*A*(P1-P2)` stays `k A (P₁ − P₂)`).
        Use the **Simplify / Expand / Factor** buttons in the sidebar when you *do* want algebra.

        **Syntax:**
        - Powers: `x^2` · Fractions: `a/b` · Roots: `sqrt(x)`, `cbrt(x)`, `root(x, n)`
        - Functions: `sin(x)`, `ln(x)`, `log(x, b)`, `exp(x)`, `abs(x)`, `norm(x)`, `floor(x)`
        - Subscripts: `x_1`, `P_wf`, `k_rw` · Plus/minus: `±` or `+-`
        - Relations anywhere: `= ≠ ≈ < > ≤ ≥ ≡ ∝` (also `<=`, `>=`, `!=`)
        - Greek: click the symbol buttons or type `α`, or `alpha`

        **Calculus:**
        - `Integral(x^2, (x, 0, 1))`, `Integral(f, x)`
        - Multiple / closed integrals: `Iint(f, x, y, Domain(D))`, `Iiint(f, x, y, z)`,
          `Oint(F, r, Domain(C))`, `Oiint(F, S)`, `Oiiint(f, V)`
        - `Derivative(f, x)`, `Partial(f, x)`, `Partial(f, x, 2)`, `Partial(f, x, y)`
        - `Sum(1/n^2, (n, 1, oo))`, `Product(...)`, `Limit(sin(x)/x, x, 0)`

        **Other:** `((a, b), (c, d))` makes a matrix · `vec(v)`, `hat(n)`, `bar(x)` accents · `binom(n, k)`
        """)

with st.sidebar:
    st.header("🎯 Quick Actions")
    st.subheader("Transform")
    col_s1, col_s2, col_s3 = st.columns(3)
    with col_s1:
        if st.button("🔧 Simplify", use_container_width=True, help="Simplify the expression"):
            simplify_expression()
    with col_s2:
        if st.button("📈 Expand", use_container_width=True, help="Expand the expression"):
            expand_expression()
    with col_s3:
        if st.button("🔍 Factor", use_container_width=True, help="Factor the expression"):
            factor_expression()

    st.divider()
    st.header("⭐ Favorites")
    if st.button("➕ Add Current to Favorites", use_container_width=True):
        add_to_favorites()

    if st.session_state.favorites:
        for i, fav in enumerate(st.session_state.favorites):
            col_f1, col_f2 = st.columns([4, 1])
            with col_f1:
                display_name = fav['name'] if len(fav['name']) <= 30 else fav['name'][:27] + "..."
                if st.button(f"⭐ {display_name}", key=f"fav_{i}", use_container_width=True):
                    st.session_state.formula = fav['formula']
                    update_formula_and_cursor()
                    st.rerun()
            with col_f2:
                if st.button("🗑️", key=f"del_fav_{i}", help="Remove"):
                    st.session_state.favorites.pop(i)
                    st.rerun()
    else:
        st.info("No favorites yet")

    st.divider()
    st.header("📚 Examples")
    examples = {
        "Quadratic Formula": "x = (-b ± sqrt(b^2 - 4*a*c))/(2*a)",
        "Darcy's Law": "q = (k*A*(P1-P2))/(μ*L)",
        "Pythagorean": "a^2 + b^2 = c^2",
        "Euler's Identity": "e^(I*π) + 1 = 0",
        "Kept as typed": "sin(0) + 2",
        "Integral": "Integral(x^2, (x, 0, 1))",
        "Double integral": "Iint(f(x, y), x, y, Domain(D))",
        "Closed line integral": "Oint(F · dr)".replace(" · dr", ", r, Domain(C)"),
        "Summation": "Sum(1/n^2, (n, 1, ∞))",
        "Derivative": "Derivative(sin(x)*cos(x), x)",
        "Partial derivative": "Partial(u, x, 2) + Partial(u, y, 2) = 0",
        "Limit": "Limit(sin(x)/x, x, 0)",
        "Matrix": "((a, b), (c, d))",
        "Binomial": "(x + y)^n",
    }
    for name, formula in examples.items():
        if st.button(f"📝 {name}", use_container_width=True, key=f"example_{name}"):
            st.session_state.formula = formula
            update_formula_and_cursor()
            st.rerun()

    st.divider()
    st.header("🕐 History")
    col_h1, col_h2 = st.columns(2)
    with col_h1:
        if st.session_state.history:
            history_json = export_history()
            if history_json:
                st.download_button(label="📥 Export", data=history_json, file_name="formula_history.json",
                                   mime="application/json", use_container_width=True)
    with col_h2:
        if st.button("🗑️ Clear", use_container_width=True):
            st.session_state.history = []
            st.rerun()

    uploaded_history = st.file_uploader("📤 Import History", type=['json'], label_visibility="collapsed")
    if uploaded_history:
        import_history(uploaded_history.read().decode())
        st.rerun()

    if st.session_state.history:
        for i, (formula, latex) in enumerate(st.session_state.history[:10]):
            display_text = formula if len(formula) <= 30 else formula[:27] + "..."
            if st.button(f"{i+1}. {display_text}", key=f"history_{i}", use_container_width=True):
                st.session_state.formula = formula
                update_formula_and_cursor()
                st.rerun()
        if len(st.session_state.history) > 10:
            st.caption(f"... and {len(st.session_state.history) - 10} more")
    else:
        st.info("No history yet")

# Main input area
col1, col2, col3, col4 = st.columns([5, 1, 1, 1])
with col1:
    st.text_input("Enter formula", key="formula", on_change=update_formula_and_cursor,
                  placeholder="e.g., x^2 + 2*x + 1 or sqrt(a^2 + b^2)")
with col2:
    st.button("⌫ Clear", key="clear_btn", on_click=clear_formula, use_container_width=True, type="secondary")
with col3:
    st.button("← Back", key="back_btn", on_click=backspace_formula, use_container_width=True, type="secondary")
with col4:
    if not st.session_state.auto_render:
        if st.button("▶️ Render", use_container_width=True, type="primary"):
            update_latex()

if st.session_state.latex:
    if st.session_state.latex.startswith("Invalid"):
        st.error(f"❌ {st.session_state.latex}")
    else:
        col_status1, col_status2 = st.columns([3, 1])
        with col_status1:
            st.success(f"✓ Valid formula | Length: {len(st.session_state.latex)} chars")
        with col_status2:
            if st.button("⭐ Add to Favorites", use_container_width=True):
                add_to_favorites()

# =====================================================================
#  SYMBOL BUTTONS  (label, text-to-insert; '|' marks the cursor position)
# =====================================================================
BUTTON_GROUPS = {
    "🔢 Mathematical": [
        ("Operators", [("+", "+"), ("−", "-"), ("×", "×"), ("÷", "÷"), ("·", "·"), ("*", "*"),
                       ("±", "±"), ("∓", "∓"), ("/", "/"), ("a/b", "(|)/()"), ("^", "^"),
                       ("x²", "^2"), ("x³", "^3"), ("xⁿ", "^(|)"), ("_", "_"), ("!", "!"),
                       ("(", "("), (")", ")"), ("[", "["), ("]", "]")]),
        ("Roots, absolute value & more", [("√", "sqrt(|)"), ("∛", "cbrt(|)"), ("ⁿ√", "root(|, n)"),
                                          ("|x|", "abs(|)"), ("‖x‖", "norm(|)"), ("⌊x⌋", "floor(|)"),
                                          ("⌈x⌉", "ceiling(|)"), ("C(n,k)", "binom(|, k)")]),
        ("Relations", [(c, c) for c in "=≠≈<>≤≥≡∝≪≫∼≅≃"]),
        ("Exponentials & logarithms", [("eˣ", "e^(|)"), ("exp", "exp(|)"), ("10ˣ", "10^(|)"),
                                       ("log", "log(|)"), ("log_b", "log(|, b)"), ("ln", "ln(|)")]),
        ("Trigonometry", [(n, f"{n}(|)") for n in
                          ["sin", "cos", "tan", "cot", "sec", "csc",
                           "arcsin", "arccos", "arctan", "arccot", "arcsec", "arccsc"]]),
        ("Hyperbolic", [(n, f"{n}(|)") for n in ["sinh", "cosh", "tanh", "coth", "sech", "csch"]]),
        ("Constants", [("π", "π"), ("e", "e"), ("i", "I"), ("∞", "∞"), ("−∞", "-∞")]),
        ("Calculus", [("∫", "Integral(|, x)"), ("∑", "Sum(|, (n, 1, oo))"),
                      ("∏", "Product(|, (n, 1, oo))"), ("lim", "Limit(|, x, 0)"),
                      ("d/dx", "Derivative(|, x)"), ("∂/∂x", "Partial(|, x)")]),
    ],
    "🔤 Greek": [
        ("Lowercase", [(c, c) for c in "αβγδεζηθικλμνξπρστυφχψω"]),
        ("Uppercase", [(c, c) for c in "ΓΔΘΛΞΠΣΥΦΨΩ"]),
        ("Variant forms", [(c, c) for c in "ϵϑϰϱςϕ"]),
    ],
    "⚙️ Engineering": [
        ("Mechanics & materials", [("σ (stress)", "σ"), ("τ (shear/torque)", "τ"), ("ε (strain)", "ε"),
                                   ("ν (Poisson)", "ν"), ("μ (friction)", "μ"), ("θ (angle)", "θ"),
                                   ("ω (ang. vel.)", "ω"), ("α (accel./coeff.)", "α"), ("δ (deflection)", "δ"),
                                   ("Δ (change)", "Δ"), ("E (modulus)", "E"), ("G (shear mod.)", "G"),
                                   ("F (force)", "F"), ("M (moment)", "M"), ("V (shear force)", "V"),
                                   ("I (inertia)", "I_x"), ("A (area)", "A")]),
        ("Common subscripted symbols", [(s, s) for s in
                                        ["σ_y", "σ_max", "σ_x", "τ_xy", "τ_max", "ε_x", "ε_y", "F_x", "F_y",
                                         "M_z", "ΔL", "ΔT", "ΔP", "ΔV", "ω_n", "T_max"]]),
        ("Units & misc", [("°", "°"), ("Ω", "Ω"), ("′", "′"), ("″", "″"), ("ℏ", "ℏ"), ("ℓ", "ℓ"),
                          ("∝", "∝"), ("≈", "≈")]),
    ],
    "🛢️ Petroleum": [
        ("Rock & fluid properties", [("φ (porosity)", "φ"), ("κ (perm)", "κ"), ("σ (tension)", "σ"),
                                     ("τ (shear)", "τ"), ("γ̇ (shear rate)", "γ̇"), ("k (perm)", "k"),
                                     ("μ (viscosity)", "μ"), ("ρ (density)", "ρ"), ("γ (sp. gravity)", "γ"),
                                     ("P (pressure)", "P"), ("q (flow rate)", "q"), ("v (velocity)", "v"),
                                     ("S (saturation)", "S"), ("c (compress.)", "c"), ("B (FVF)", "B"),
                                     ("z (Z-factor)", "z"), ("R (GOR)", "R"), ("h (net pay)", "h")]),
        ("Subscripted symbols", [(s, s) for s in
                                 ["k_r", "k_ro", "k_rw", "k_rg", "S_w", "S_o", "S_g", "S_wc", "S_or",
                                  "B_o", "B_w", "B_g", "μ_o", "μ_w", "μ_g", "P_wf", "P_i", "P_b",
                                  "q_o", "q_w", "q_g", "R_s", "c_t", "r_w", "r_e", "ΔP"]]),
    ],
    "➕ Advanced": [
        ("Integrals", [("∫", "Integral(|, x)"), ("∫ₐᵇ", "Integral(|, (x, a, b))"),
                       ("∫₋∞^∞", "Integral(|, (x, -∞, ∞))"),
                       ("∫∫ (nested)", "Integral(|, (x, a, b), (y, c, d))"),
                       ("∬", "Iint(|, x, y)"), ("∬_D", "Iint(|, x, y, Domain(D))"),
                       ("∭", "Iiint(|, x, y, z)"), ("∭_V", "Iiint(|, x, y, z, Domain(V))"),
                       ("∮", "Oint(|, r)"), ("∮_C", "Oint(|, r, Domain(C))"),
                       ("∯", "Oiint(|, S)"), ("∯_S", "Oiint(|, S, Domain(S))"),
                       ("∰", "Oiiint(|, V)")]),
        ("Sums, products & limits", [("∑", "Sum(|, (n, 1, oo))"), ("∑ finite", "Sum(|, (i, 1, N))"),
                                     ("∏", "Product(|, (n, 1, oo))"), ("lim x→0", "Limit(|, x, 0)"),
                                     ("lim x→0⁺", "Limit(|, x, 0, '+')"), ("lim x→0⁻", "Limit(|, x, 0, '-')"),
                                     ("lim x→∞", "Limit(|, x, oo)")]),
        ("Derivatives & vector calculus", [("d/dx", "Derivative(|, x)"), ("dⁿ/dxⁿ", "Derivative(|, (x, n))"),
                                           ("∂/∂x", "Partial(|, x)"), ("∂²/∂x²", "Partial(|, x, 2)"),
                                           ("∂²/∂x∂y", "Partial(|, x, y)"), ("∂", "∂"), ("∇", "∇"),
                                           ("∇²", "∇^2"), ("∇·", "∇ · "), ("∇×", "∇ × ")]),
        ("Set theory", [(c, c) for c in "∈∉∋⊂⊆⊃⊇∪∩∖∅ℝℕℤℚℂ"]),
        ("Logic", [(c, c) for c in "∀∃∄¬∧∨⊢⊨∴∵"]),
        ("Arrows", [(c, c) for c in "→←↔↦⇒⇐⇔"]),
        ("Geometry & misc", [(c, c) for c in "∠⊥∥°′″⊗⊕⊖⊙∘∗†ℏℓℵ⋯…⋮⋱"]),
        ("Accents & styles", [(n, f"{n}(|)") for n in
                              ["vec", "hat", "bar", "dot", "ddot", "tilde", "overline", "underline",
                               "mathbf", "mathbb", "mathcal", "mathrm"]]),
        ("Matrices", [("2×2", "((a, b), (c, d))"), ("3×3", "((a, b, c), (d, e, f), (g, h, i))"),
                      ("column", "((a,), (b,), (c,))"), ("row", "((a, b, c),)")]),
    ],
}

tabs = st.tabs(list(BUTTON_GROUPS.keys()))
for tab, (group_name, sections) in zip(tabs, BUTTON_GROUPS.items()):
    with tab:
        for s_idx, (title, items) in enumerate(sections):
            st.caption(title)
            cols = st.columns(8)
            for i, (label, text) in enumerate(items):
                with cols[i % 8]:
                    st.button(label, key=f"{group_name}_{s_idx}_{i}",
                              on_click=partial(insert_at_cursor, text),
                              help=f"Insert {text.replace('|', '')}",
                              use_container_width=True, type="secondary")

st.divider()

col_latex1, col_latex2 = st.columns([4, 1])
with col_latex1:
    st.text_input("LaTeX version (edit to modify directly)", key="latex", on_change=update_from_latex,
                  placeholder="LaTeX code will appear here")
with col_latex2:
    if st.session_state.latex and not st.session_state.latex.startswith("Invalid"):
        if st.button("📋 Copy LaTeX", use_container_width=True, type="primary"):
            st.code(st.session_state.latex, language="latex")
            st.info("LaTeX code displayed above - copy manually")

st.write("### 📊 Rendered Output:")

if st.session_state.latex and not st.session_state.latex.startswith("Invalid"):
    try:
        st.latex(st.session_state.latex)

        img_b64 = latex_to_image(st.session_state.latex, st.session_state.font_size, 'white', 'black')

        col1, col2, col3 = st.columns(3)
        with col1:
            st.download_button(label="📥 Download LaTeX (.tex)", data=st.session_state.latex,
                               file_name="formula.tex", mime="text/plain", use_container_width=True)
        with col2:
            if img_b64:
                st.download_button(label="📥 Download PNG", data=base64.b64decode(img_b64),
                                   file_name="formula.png", mime="image/png", use_container_width=True)
        with col3:
            st.download_button(
                label="📥 Full LaTeX Document",
                data=f"\\documentclass{{article}}\n\\usepackage{{amsmath,amssymb,esint,gensymb}}\n\\begin{{document}}\n\\[{st.session_state.latex}\\]\n\\end{{document}}",
                file_name="formula_document.tex", mime="text/plain", use_container_width=True)

        copy_js = """
        <script src="https://cdnjs.cloudflare.com/ajax/libs/mathjax/3.2.2/es5/tex-mml-chtml.min.js"></script>
        <script>
        function flash(button, ok, label) {
            button.style.backgroundColor = ok ? '#00c853' : '#ff1744';
            button.innerText = ok ? '✓ Copied!' : 'Failed';
            setTimeout(() => { button.style.backgroundColor = '#0f80c1'; button.innerText = label; }, 1500);
        }
        function copyLatexText() {
            const button = document.getElementById('copy-latex-btn');
            const latexCode = document.getElementById('latex-content').innerText;
            navigator.clipboard.writeText(latexCode).then(() => flash(button, true, '📋 Copy LaTeX'))
                .catch(() => flash(button, false, '📋 Copy LaTeX'));
        }
        async function copyForWord() {
            const button = document.getElementById('copy-word-btn');
            const latexCode = document.getElementById('latex-content').innerText;
            try {
                const mathml = await MathJax.tex2mmlPromise(latexCode);
                const blob = new Blob([`<!DOCTYPE html><html><body>${mathml}</body></html>`], { type: 'text/html' });
                await navigator.clipboard.write([new ClipboardItem({ 'text/html': blob })]);
                flash(button, true, '📄 Copy for Word');
            } catch (err) { flash(button, false, '📄 Copy for Word'); }
        }
        async function copyAsImage() {
            const button = document.getElementById('copy-image-btn');
            const imgElement = document.getElementById('latex-image');
            if (!imgElement) { flash(button, false, '🖼️ Copy as Image'); return; }
            try {
                const blob = await (await fetch(imgElement.src)).blob();
                await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
                flash(button, true, '🖼️ Copy as Image');
            } catch (err) { flash(button, false, '🖼️ Copy as Image'); }
        }
        </script>
        """

        html_content = f"""
        {copy_js}
        <div style="max-height:600px; overflow-y:auto; border: 2px solid #e0e0e0; padding: 25px;
                    border-radius: 12px; background: linear-gradient(to bottom, #ffffff, #f8f9fa);
                    box-shadow: 0 4px 6px rgba(0,0,0,0.1);">
            <div id="latex-content" style="display:none;">{html.escape(st.session_state.latex)}</div>
        """
        if img_b64:
            html_content += f"""
            <div style="text-align: center; background-color: white; padding: 30px;
                        border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.05);">
                <img id="latex-image" src="data:image/png;base64,{img_b64}" style="max-width: 100%; height: auto;" />
            </div>
            """
        else:
            html_content += ("<p style='color:#b26a00; text-align:center;'>⚠️ Image preview unavailable for this "
                             "expression (the image renderer doesn't support some commands). "
                             "LaTeX copy and download still work.</p>")

        btn_style = ("background-color:#0f80c1;color:white;padding:14px 28px;border:none;border-radius:8px;"
                     "cursor:pointer;font-weight:600;font-size:15px;transition:all 0.3s;"
                     "box-shadow: 0 2px 4px rgba(0,0,0,0.2);")
        html_content += f"""
            <div style="display:flex; gap:12px; margin-top:25px; justify-content: center; flex-wrap: wrap;">
                <button id="copy-latex-btn" onclick="copyLatexText()" style="{btn_style}">📋 Copy LaTeX</button>
                <button id="copy-word-btn" onclick="copyForWord()" style="{btn_style}">📄 Copy for Word</button>
                <button id="copy-image-btn" onclick="copyAsImage()" style="{btn_style}">🖼️ Copy as Image</button>
            </div>
        </div>
        """

        latex_length = len(st.session_state.latex)
        dynamic_height = max(450, min(750, 450 + (latex_length // 20) * 10))
        components.html(html_content, height=dynamic_height)

        with st.expander("📝 View LaTeX Source Code"):
            st.code(st.session_state.latex, language="latex")

    except Exception as e:
        st.error(f"❌ Unable to render LaTeX: {str(e)}")
else:
    st.info("👆 Enter a valid formula or LaTeX code above to see the rendering.")

st.divider()
st.markdown("""
    <div style='text-align: center; padding: 20px; background-color: #f8f9fa; border-radius: 8px;'>
        <h4 style='margin: 0; color: #333;'>💡 Pro Tips</h4>
        <p style='margin: 10px 0; color: #666;'>
            • Your input is kept exactly as typed — nothing is calculated for you •
            Use symbol buttons for quick insertion • Enable auto-render for live preview •
            Save favorites for frequently used formulas • Use simplify/expand/factor only when you want algebra
        </p>
    </div>
""", unsafe_allow_html=True)
