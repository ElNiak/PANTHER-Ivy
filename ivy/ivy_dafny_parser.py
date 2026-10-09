#
# Copyright (c) Microsoft Corporation. All Rights Reserved.
#
from .ivy_dafny_lexer import *
from .ivy_dafny_grammar import *
from .ivy_utils import p_error, parse_with, build_parser

import ply.yacc as yacc

import sys
parser = build_parser(sys.modules[__name__], 'ivy_dafny_parsetab', start='top')

def parse(s):
    return parse_with(s,parser,lexer)

if __name__ == "__main__":
    print(parser.parse('var x : y; method P(x:T) ensures x == y; {x := y;}'))
