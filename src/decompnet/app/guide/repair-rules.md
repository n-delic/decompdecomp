# Repair rules: teach the library a rewrite

When you fix a near-match by rewriting one C shape into another, and the same shape will turn up in other functions,
save the rewrite as a rule with `add_repair_rule(function, rule)`. The draft pass, the beam and the Deep Permuter then
try it on every function of the game, and it is judged like any other repair: a rule only proposes C, the judge decides.

A rule is a JSON object. This is the library's own `abs_idiom` rule, four sites and all (a hand-written absolute value becomes `abs()`):

```json
{
  "schema": 1,
  "id": "abs_idiom",
  "families": [
    "abs_idiom",
    "abs_idiom_one"
  ],
  "archs": [
    "mips"
  ],
  "order": 63,
  "gate": [
    {
      "asm_has": [
        "negu",
        "neg",
        {
          "op": [
            "subu",
            "sub"
          ],
          "argc": 3,
          "arg1": "$zero"
        }
      ]
    }
  ],
  "sites": [
    {
      "match": "^(?P<lead>[ \\t]*)(?P<var>@IDENT@)\\s*=\\s*(?P<expr>[^;{}]+?)\\s*;[ \\t]*\\n[ \\t]*if\\s*\\(\\s*(?P<test>[^;{}]+?)\\s*<\\s*0\\s*\\)\\s*\\{\\s*(?P=var)\\s*=\\s*-\\s*(?P=var)\\s*;\\s*\\}(?!\\s*else\\b)",
      "where": [
        {
          "group_equals_any": {
            "group": "test",
            "of": [
              "var",
              "expr"
            ]
          }
        },
        {
          "declared_type": {
            "group": "var",
            "kind": "integer"
          }
        }
      ],
      "replace": "{lead}{var} = abs({expr:strip});"
    },
    {
      "match": "^(?P<lead>[ \\t]*)if\\s*\\(\\s*(?P<var>@IDENT@)\\s*<\\s*0\\s*\\)\\s*\\{\\s*(?P=var)\\s*=\\s*-\\s*(?P=var)\\s*;\\s*\\}(?!\\s*else\\b)",
      "where": [
        {
          "declared_type": {
            "group": "var",
            "kind": "integer"
          }
        }
      ],
      "replace": "{lead}{var} = abs({var});"
    },
    {
      "match": "^(?P<lead>[ \\t]*)(?P<var>@IDENT@)\\s*=\\s*(?P<expr>[^;{}]+?)\\s*;[ \\t]*\\n[ \\t]*if\\s*\\(\\s*0\\s*>\\s*(?P<test>[^;{}]+?)\\s*\\)\\s*\\{\\s*(?P=var)\\s*=\\s*-\\s*(?P=var)\\s*;\\s*\\}(?!\\s*else\\b)",
      "where": [
        {
          "group_equals_any": {
            "group": "test",
            "of": [
              "var",
              "expr"
            ]
          }
        },
        {
          "declared_type": {
            "group": "var",
            "kind": "integer"
          }
        }
      ],
      "replace": "{lead}{var} = abs({expr:strip});"
    },
    {
      "match": "^(?P<lead>[ \\t]*)if\\s*\\(\\s*0\\s*>\\s*(?P<var>@IDENT@)\\s*\\)\\s*\\{\\s*(?P=var)\\s*=\\s*-\\s*(?P=var)\\s*;\\s*\\}(?!\\s*else\\b)",
      "where": [
        {
          "declared_type": {
            "group": "var",
            "kind": "integer"
          }
        }
      ],
      "replace": "{lead}{var} = abs({var});"
    }
  ],
  "prepend_unless_declared": {
    "pattern": "^[ \\t]*(?:extern[ \\t]+)?(?:int|s32)[ \\t]+abs\\s*\\(",
    "text": "int abs(int);\n"
  },
  "children": {
    "all": "abs_idiom",
    "each": {
      "family": "abs_idiom_one",
      "when_sites_over": 1,
      "max": 7
    }
  }
}
```

- `id` and every family are lower-case names. A rule is saved as `<id>.json`; adding the same id again replaces it, which
  is how you correct one. An id of a rule the library ships is refused.
- `gate` (optional) makes the rule do nothing unless the target's assembly has one of the listed instructions.
- `sites` (at most 10, each with at most 4 `where` guards): `match` is a Python regular expression (multi-line) run
  with comments and strings blanked, on the part `"in"` names: the function's `body` (the default), its `signature` (the parameter list), the `declarations` before its
  definition (externs, prototypes), its `return_type` (the definition up to its name), or `helpers` (the bodies of the
  `static` or `inline` functions of the file that it calls). Library releases before a place refuse a rule that names it.
  In `match`, `@IDENT@` is a C identifier, `@INTEGER@` an integer type, `@PARENS@`
  one balanced parenthesised group (without `;{}`) and `@BODY@` what stands between a block's braces, its own blocks
  included (`\\{(?P<body>@BODY@)\\}`), both up to ten deep. `@PARAM0@` to `@PARAM9@`, in `match` and in `replace`, is the
  name of the function's own parameter of that number (0 is the first), so a rule can ask for "the first parameter"
  whatever the draft calls it; a site naming a parameter the function lacks, or has with no name, matches nothing. The
  token is not read in a `where` pattern: capture it (`(?P<p>@PARAM0@)`) and write `{p}` there. Each `{group}` in
  `replace` is that group's text (`{group:strip}` without surrounding blanks). A later site never takes text an earlier site took. `where` guards:
  `group_equals_any`, `group_differs` (`{"group": "g1", "from": ["g2"]}`: the text of `g1` is none of the others',
  as in "the two operands are not the same variable"), `declared_type` (the named group is declared an integer in the
  function, or a 64-bit one with `"kind": "int64"`; `"kind": "byte_array"` asks for `extern u8 name[];` above it), `never_written_through` (`{"never_written_through": "g"}`: the named
  group is a pointer the body only reads through, never writing its pointee or handing its value on, as adding `const`
  to it needs), `never_read_after` (`{"never_read_after": "g"}`: the local the group names is not read after the site
  before it is assigned again, so its assignment can go; a site in a loop or before a `goto` or label is refused),
  `group_compares` (`{"group_compares": {"group": "k", "op": ">=", "than": "n"}}`, or `">"`: both groups captured
  integer literals and `k` is at least, or above, `n`, as when a `while (j != k)` left at `j >= n` is a `for` skipping
  `k` only then; `"op": "=="` with an optional `"plus": 1` asks that `k` is `n` plus that, as the subscripts of three
  stores in a row are, `rules/frame_word_run_record_copy.json`, and library releases before it refuse a rule that has
  it), `group_lacks` (`{"group_lacks": {"group": "body", "word": "continue"}}`: the captured text never says
  the word; `"word": "{other}"` asks the same of the text another group captured, as `{"group": "mid", "word": "{p}"}` for
  "the lines between never mention that pointer", and library releases before it refuse a rule that has it) and `asm_matches`. (Library releases before `group_differs`, `never_written_through`, `never_read_after`, `group_compares` or `group_lacks` refuse a rule that
  has them.)
- `{"declared_as": {"group": "v", "type": "f32 \\[3\\]"}}` takes a site only when the name the group captured is declared
  with that type, in the function (its parameters too) or else in the file before it. `type` is a regular expression for
  all of the declaration with the name taken out: the base type, a space, then its stars and dimensions (`s32`, `u8 \\*`,
  `unsigned int \\*`, `u8 \\[\\]`); storage words such as `extern` and `const` are left out of it.
- A named group in the `type` of `declared_as` or `member_declared_as` can be written in `replace` and `declare` as
  `{type_of:name}`, so a fresh local gets the type of something the site captured: with
  `{"declared_as": {"group": "dst", "type": "(?P<cursor>\\w+ \\*+)"}}`,
  `"declare": "{type_of:cursor}__head = *{p};"` declares a local of `dst`'s own type
  (`rules/parameter_pointee_loaded_at_entry.json`). Put a space after a type that ends in a word:
  `{type_of:type} __first_{v};`. (Library releases before this refuse a rule that has it.)
- `{"body_before": {"has": "..."}}` or `{"body_before": {"lacks": "..."}}` looks for a multi-line regular expression in
  the function's body from its opening brace up to the site, and `body_through` in the body up to the site's end, the
  site included. `{group}` in it is the text the site captured, as in `asm_matches`. `lacks` does not look at what the
  rule's earlier sites took. `{"body_before": {"lacks": "\\breturn\\b"}}` is "nothing returns before here".
- A body site with `"nearest": "^[ \\t]*{v} = (?P<load>[^;=]+);"` reads the statement that gave a local its value: a
  multi-line regular expression whose last match before the site lends the site its named groups, for `replace`, the
  guards and the other keys (`{group}` in it is the text the site captured; its own group names must be new). The match
  counts only when every path to the site passed it: not in a block that has closed since, no label between, and nothing
  it captured assigned since. A site without such a match is left alone.
- `{"member_offset": {"record": "t", "member": "f", "from": "k", "offset": "x"}}` holds when the literal `x` captured is
  the literal `k` plus the place of member `f` in the record type `t` (a `typedef struct` of the file or its header):
  `*(f32 *)(o + 0xF0)` is the `x` of the record at `o + 0xC0`. With `"type": "g"` the type `g` captured must also be the
  member's own (`rules/biased_record_view_member_update.json` uses both keys).
- `{"member_declared_as": {"base": "p", "member": "m", "type": "u8 \\[[^\\]]*\\]"}}` is `declared_as` for a member: the
  record the local or global `p` is or points at declares `m` with that type. It is false when the record's definition is
  in neither the file nor its header. (Library releases before `nearest`, `member_offset` or `member_declared_as` refuse a
  rule that has them.)
- `{"derives_from": {"group": "class", "base": "(?P<base>\\w+)"}}` is a C++ class or struct the file declares with a base: `base` must
  match the first base's name, and `{type_of:base}` writes it (`rules/derived_pointer_copy_from_base_local.json`). (Library
  releases before this refuse a rule that has it.)
- `{"asm_matches": "..."}` takes a site only when the target's assembly agrees with it: a multi-line regular expression
  on the target's code, one instruction a line with single spaces (`addiu $t6, $t6, %lo(D_80012340)`), where `{group}` is
  the text the site captured. `"^addiu (?P<r>\\$\\w+), \\$\\w+, %lo\\({sym}\\)\\naddiu \\$\\w+, (?P=r), {k}$"` asks for
  the captured symbol's address with the captured constant added separately. (Library releases before this guard refuse
  a rule that has it.) The code is the target's listing as `get_assembly` gives it, not the diff view: shift amounts in
  decimal (`sll $t6, $t3, 16`, where the diff shows `0x10`), offsets in hex, float registers by name (`$ft3`, `$fv0`).
  A guard written in the diff's spelling never takes a site. Checking a rule with the library's binary, pass the listing
  (`run rule:<id> FILE.c --function F --asm FILE.s`): without it an assembly guard takes no site either.
- What only the target knows can be written into the C: `{asm:name}` in `replace`, and in the `pattern` and `text` of
  `prepend_unless_declared`, is the text of the `(?P<name>...)` group of the site's `asm_matches` pattern. With
  `"unnamed_in_body": "name"` beside `asm_matches`, the first match of the target whose `name` the function never
  mentions is taken (`rules/inserted_volatile_read_lhu.json` in the library inserts a discarded volatile read of such a
  global). (Library releases before this refuse a rule that has either.) `{asm:name:f32}` writes a captured word as the
  float it is (`0x41800000` as `16.0f`), and the site is left alone when the word is an infinity or not a number.
- A body site with `"row_table": {"table": "t", "row": "k", "element": "c"}` (`element` optional: the type of a cast
  the read goes through) is one read of a flat table at `row * K`: the table's `extern T NAME[];` becomes `NAME[][K]`,
  only when every mention of the table is such a read at one stride and the shared header does not name it
  (`rules/flat_table_row_subscript.json`). Such a rule has no `children.each`.
- A site with `"drop_unused": ["t"]` folds away the local its group names: the declaration goes once nothing else
  mentions it.
- A body site with `"declare": "void *__addr_{p}_{k} = {p} + {k};"` adds that line, its `{group}`s filled from the match,
  at the head of the function's body after its leading declarations, for a fresh local the replacement names. One line,
  ending in `;`; the same text is declared once however many matches make it, and a child of one site carries only that
  site's line (`rules/repeated_offset_address_head_local.json` in the library). (Library releases before this refuse a
  rule that has it.)
- A later site can ask for what an earlier one captured: `@SAME:name@` in its `match` is that text, taken literally, and
  `{same:name}` in its `replace` writes it (a row pointer's table and stride named in the body and then in the extern's
  declaration, `rules/row_pointer_over_flat_table_as_rows.json`; the callee of one call and its prototype,
  `rules/float_pick_int_argument_call_in_arms.json`). The first edit that captured the name lends it, in the order of the
  sites; a site asking for a name no edit has captured makes none. Such a rule has no `children.each`. (Library releases
  before this refuse a rule that asks.)
- A site with `"companion": true` only edits beside another site: a rule whose companions alone matched makes no child
  (`void *arg0` in the signature becoming `u8 *arg0` because a body site steps it).
- A body site with `"spare_local": {"as": "n", "type": "s32|u32|int"}` is lent a local the function already has and no
  longer needs there, as the group `n` for `replace` and the guards: `"replace": "{lead}{n} = {load};\n{lead}{f}({a}{n});"`
  stages a call's argument in it. `type` is `declared_as`'s spelling. The local is declared at the head of the function, the
  site never mentions it, nothing reads it afterwards before it is set again (`never_read_after`), its address is never
  taken, and one the function already uses is preferred. A site with no such local is left alone. Use it where a new
  local (`declare`) would add a stack home the target has not (`rules/ido_global_load_argument_spare_local.json`).
- The guard `{"inside_loop": true}` takes a body site only in the braces of a `for`, `while` or `do`.
- A site with `"must_vanish": ["t"]` names locals the rule takes apart: there is no child while the function still uses
  one of them, outside its declaration, after every edit. A rule with a `companion` or a `must_vanish` site has no
  `children.each`. (Library releases before `declared_as`, `body_before`, `body_through`, `companion`,
  `must_vanish` or a ninth and tenth site refuse a rule that has them; those before the parameter tokens never match
  one, and those before `{asm:name:f32}` write it into the C as it stands.)
- `children.all` is one child with every site rewritten; `children.each` adds one child per site. With
  `"require_all_sites": true` there is no child unless every site made an edit, so half a rewrite is never offered.
  (Library releases before these keys, tokens or kinds refuse a rule that has them.)
- `"children": {"cross": {"family": "f", "max": 16}}` is one child for each choice of one edit of every site (at most 24),
  for halves that are each worse alone when one of them can stand at many places: an empty block at any point of a loop,
  with one of two equal literals written unsigned (`rules/ido_loop_block_split_unshared_constant.json`). The first
  site's edits are the outer loop. It needs two sites or more, and no `@SAME:`, `{same:}`, `row_table` or `must_vanish`.
  (Library releases before `spare_local`, `inside_loop` or `children.cross` refuse a rule that has them.)
- Escape every backslash in the JSON string (`\\s`, `\\t`, `\\(`). A pattern that repeats a repeated group, like `(a+)+`,
  is refused, and so is one over 2,000 characters.

The tool tries the rule on `function`'s current C and saves it only when it makes at least one child there; its answer
shows what each child changes. Then try a child with `compile_variants`. A rule that only proposes the right C on one
function is still worth saving if the shape is a compiler idiom; one that mentions a single variable name is not.
A rewrite that needs to walk blocks or track scopes can't be written as a rule: report it with `report_repair`.
