"""Capability contracts and structured outcomes, independent of the planner."""
from dataclasses import dataclass, field
from typing import Callable


class ToolError(Exception):
    def __init__(self, message, kind='invalid', ambiguous=False):
        super().__init__(message)
        self.kind, self.ambiguous = kind, ambiguous


@dataclass
class Result:
    summary: str
    verified: bool = True
    data: dict = field(default_factory=dict)
    evidence: list = field(default_factory=list)
    gaps: list = field(default_factory=list)


@dataclass
class Capability:
    name: str
    purpose: str
    handler: Callable
    inputs: dict = field(default_factory=dict)
    required: tuple = ()
    effect: str = 'read'
    timeout: float = 30
    verification: str = 'Structured tool evidence'
    preconditions: tuple = ()
    choices: dict = field(default_factory=dict)

    def validate(self, args):
        if not isinstance(args, dict) or set(args) - set(self.inputs):
            raise ToolError('Unknown tool arguments')
        types = {'string':str, 'integer':int, 'array':list, 'object':dict, 'boolean':bool}
        for name in self.required:
            if name not in args or args[name] in (None, ''):
                raise ToolError(f'Missing argument: {name}')
        for key, value in args.items():
            if not isinstance(value, types[self.inputs[key]]):
                raise ToolError(f'Invalid type for {key}')
            if key in self.choices and value not in self.choices[key]:
                raise ToolError(f'Unsupported {key}: {value}. Allowed values: '+', '.join(self.choices[key]))

    def describe(self):
        return dict(name=self.name, purpose=self.purpose, inputs=self.inputs, required=self.required,
                    effect=self.effect, approval=self.effect == 'external', choices=self.choices,
                    timeout=self.timeout, verification=self.verification, preconditions=self.preconditions,
                    output={'summary':'string','verified':'boolean','data':'object','evidence':'array','gaps':'array'},
                    failures=['transient','unavailable','invalid','insufficient','ambiguous'])


class Registry:
    def __init__(self):
        self.tools = {}

    def add(self, capability):
        self.tools[capability.name] = capability

    def get(self, name):
        if name not in self.tools:
            raise ToolError(f'Unknown capability: {name}')
        return self.tools[name]

    def describe(self):
        return [tool.describe() for tool in self.tools.values()]
