# Expression language

FloorMesh uses one small expression language wherever configuration needs a
condition:

- **widget states and events**: `when: "attributes.battery < 20"`,
  `when: "event.zone.type == 'danger'"`;
- **view filters**: `where: "status != 'offline'"`.

It is deliberately minimal. There are no function calls, loops or
assignments. Expressions are parsed by a dedicated parser
(`floormesh.core.expressions`), never by `eval`, and they are always evaluated
by the server: clients receive the results, not the expressions.

## At a glance

```text
status == 'error'
attributes.battery < 20 and not attributes.charging
'line-3' in tags or kind in ['agv', 'forklift']
attributes['lift-height'] >= 1.5
position.floor == 'A1' and status not in ['offline', 'maintenance']
```

## Values

| Syntax                        | Meaning                                             |
| ----------------------------- | --------------------------------------------------- |
| `42`, `-3`, `4.5`, `1e3`      | Numbers (integers and decimals compare as equal: `20 == 20.0`) |
| `'text'`, `"text"`            | Strings; escapes `\'`, `\"`, `\\`, `\n`, `\t`       |
| `true`, `false`               | Booleans                                            |
| `null`                        | No value                                            |
| `[1, 'a', null]`              | Lists (a trailing comma is allowed)                 |

## Paths

A name reads a value from the evaluation context. Follow it with `.field` or
with `['key']` for keys that are not plain names, and with `[0]` for list
indices:

```text
status
attributes.battery
attributes['lift-height']
tags[0]
event.zone.type
```

A missing key, an index past the end, or a step through something that is not
a mapping or a list yields `null`. It is never an error. Paths only read mapping
keys and list indices from plain data; they cannot reach anything else.

Keywords (`and`, `or`, `not`, `in`, `true`, `false`, `null`) cannot follow a
dot. Write `attributes['in']` instead of `attributes.in`.

### Available names

What a path can start with depends on where the expression is used. Unknown
names are rejected when the configuration is loaded, so a typo such as
`stauts == 'error'` fails early with the list of valid names.

| Where                 | Names                                                               |
| --------------------- | ------------------------------------------------------------------- |
| Entity conditions     | `id`, `kind`, `source`, `position`, `status`, `attributes`, `tags`  |
| Widget event triggers | the entity names plus `event` (the bus event that fired)            |

Entity fields have the shape of the [contract](../contracts/README.md):
`position.x`, `position.floor`, `position.ts_source` (an ISO 8601 UTC string), and so on.

## Operators

From lowest to highest precedence:

| Operator                     | Meaning                                                         |
| ---------------------------- | --------------------------------------------------------------- |
| `a or b`                     | True if either side is truthy                                   |
| `a and b`                    | True if both sides are truthy                                   |
| `not a`                      | True if `a` is not truthy                                       |
| `==` `!=` `<` `<=` `>` `>=` `in` `not in` | Comparisons (see below). They do not chain: write `0 < x and x < 20` |
| `-a`                         | Negation of a number (`null` for anything else)                 |
| `( … )`                      | Grouping                                                        |

`and` and `or` stop evaluating as soon as the result is known.

### Truthiness

As in Python, `false`, `null`, `0`, `''`, `[]` and empty mappings are falsy;
everything else is truthy. A widget state is active and an entity passes a view
filter when the expression is truthy.

### Comparisons

- **Equality** (`==`, `!=`) never converts types. Numbers compare by value
  (`20 == 20.0`), but booleans are not numbers (`1 == true` is false) and
  strings are not numbers (`'1' == 1` is false). Lists and mappings compare
  element by element. `null == null` is true.
- **Ordering** (`<`, `<=`, `>`, `>=`) compares numbers with numbers and strings
  with strings (alphabetically, which also orders ISO 8601 timestamps). Any other
  combination, including anything with `null`, is **false**. So
  `attributes.battery < 20` is false when the battery is unknown.
- **Membership** (`in`, `not in`): an item is `in` a list if it equals one of its
  elements, a string is `in` another string if it is a substring, and a string is
  `in` a mapping if it is one of its keys. Anything else is not `in`.

Mind the negations. Because missing values compare false, `not
(attributes.battery < 20)` is **true** when the battery is unknown. Write
`attributes.battery >= 20` to require a known, high battery. Likewise,
`status != 'offline'` keeps entities that have no status at all.

## Errors

Syntax errors say where the problem is. Common mistakes get a hint:

```text
status == 'error' && true   →  unexpected '&&' (use 'and') at column 19
status = 'error'            →  unexpected '=' (use '==' to compare) at column 8
attributes.load == True     →  unexpected 'True' (use 'true'), expected a value at column 20
1 < x < 20                  →  unexpected '<', comparisons cannot be chained: combine them with 'and' at column 7
```

## Limits

An expression is at most 2000 characters long and nests at most 32 levels
deep (parentheses, lists, `not` and `-`). These bounds keep parsing and
evaluation cheap, even for configuration from untrusted sources. Evaluation
never raises: any expression that parses can be evaluated against any data.

## Grammar

```ebnf
expression = or ;
or         = and , { "or" , and } ;
and        = not , { "and" , not } ;
not        = "not" , not | comparison ;
comparison = unary , [ compare_op , unary ] ;
compare_op = "==" | "!=" | "<" | "<=" | ">" | ">=" | "in" | "not" , "in" ;
unary      = "-" , unary | primary ;
primary    = number | string | "true" | "false" | "null"
           | "[" , [ expression , { "," , expression } , [ "," ] ] , "]"
           | path
           | "(" , expression , ")" ;
path       = name , { "." , name | "[" , ( string | digits ) , "]" } ;
name       = ( letter | "_" ) , { letter | digit | "_" } ;   (* not a keyword *)
```
