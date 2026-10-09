#
# Copyright (c) Microsoft Corporation. All Rights Reserved.
#
from .ivy_lexer import *
import ply.yacc as yacc

# Parser for formulas

precedence = (
    ('left', 'SEMI'),
    ('left', 'GLOBALLY', 'EVENTUALLY'),
    ('left', 'IF'),
    ('left', 'ELSE'),
    ('left', 'OR'),
    ('left', 'AND'),
    ('left', 'TILDA'),
    ('left', 'EQ','LE','LT','GE','GT'),
    ('left', 'TILDAEQ'),
    ('left', 'COLON'),
    ('left', 'PLUS'),
    ('left', 'MINUS'),
    ('left', 'TIMES'),
    ('left', 'DIV'),
    ('left', 'DOLLAR'),
    ('left', 'OLD'),
    ('left', 'DOT'),
)

from .ivy_logic_parser import *

def p_error(token):
    raise LogicParseError(token,"syntax error")

import sys
from . import ivy_utils as iu
formula_parser = iu.build_parser(sys.modules[__name__], 'ivy_formulatab', start='fmla')
#formula_parser = yacc.yacc(start = 'fmla', tabmodule='ivy_formulatab')
term_parser = iu.build_parser(sys.modules[__name__], 'ivy_termtab', start='term')
