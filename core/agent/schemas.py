"""Bounded structured generation contracts; semantic validation remains in the planner."""


def object_schema(properties):
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}


TEXT={'type':'string'}
PLAN=object_schema({
    'category':{'type':'string','enum':['research','document','desktop','general']},
    'goals':{'type':'array','minItems':1,'maxItems':16,
             'items':object_schema({'id':TEXT,'description':TEXT})},
    'actions':{'type':'array','maxItems':16,'items':object_schema({
        'tool':TEXT,'args':{'type':'object'},'goal':TEXT,
        'requires':{'type':'array','items':TEXT},'expect':TEXT})},
    'decision':TEXT,'question':TEXT,
})
CONTENT=object_schema({
    'entries':{'type':'array','minItems':1,'maxItems':24,
               'items':object_schema({'text':TEXT,'source':TEXT,'quote':TEXT})},
    'uncertainties':{'type':'array','items':TEXT},
})
