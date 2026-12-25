from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = 'Compare the Django models with the database that Liquibase built. Fails when they disagree.'

    def handle(self, *a, **o):
        problems = []
        with connection.cursor() as cur:
            tables = set(connection.introspection.table_names(cur))
            for model in apps.get_models(include_auto_created=True):
                meta = model._meta
                if not meta.managed or meta.proxy:
                    continue
                if meta.db_table not in tables:
                    problems.append(f'{meta.db_table}: table is missing')
                    continue
                cur.execute('SELECT attname, format_type(atttypid, atttypmod), NOT attnotnull FROM pg_attribute '
                            'WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped', [meta.db_table])
                actual = {name: (typ, null) for name, typ, null in cur.fetchall()}
                wanted = {}
                for f in meta.local_concrete_fields:
                    typ = f.rel_db_type(connection) if f.is_relation else f.db_type(connection)
                    wanted[f.column] = (_canonical(typ), f.null)
                for col, spec in wanted.items():
                    if col not in actual:
                        problems.append(f'{meta.db_table}.{col}: column is missing')
                    elif actual[col] != spec and (actual[col], spec) != (('bigint', False), ('integer', False)):
                        problems.append(f'{meta.db_table}.{col}: database has {actual[col]}, model wants {spec}')
                problems += [f'{meta.db_table}.{c}: not in the model' for c in actual.keys() - wanted.keys()]
                have = {tuple(c['columns']) for c in connection.introspection.get_constraints(cur, meta.db_table).values() if c['index'] or c['unique']}
                needed = [tuple(meta.get_field(n.lstrip('-')).column for n in i.fields) for i in meta.indexes if i.fields]
                needed += [tuple(meta.get_field(n).column for n in c.fields) for c in meta.constraints if getattr(c, 'fields', None)]
                needed += [(f.column,) for f in meta.local_concrete_fields if f.unique or f.db_index]
                problems += [f"{meta.db_table}: no index on ({', '.join(n)})" for n in dict.fromkeys(needed) if n not in have]
        if problems:
            raise CommandError('The schema does not match the models:\n  ' + '\n  '.join(problems))
        self.stdout.write('schema matches the models')



def _canonical(typ: str) -> str:
    """Django's column type in the spelling PostgreSQL reports."""
    t = typ.lower()
    t = t.replace('varchar', 'character varying')
    return {'serial': 'integer', 'bigserial': 'bigint', 'bool': 'boolean'}.get(t, t)
