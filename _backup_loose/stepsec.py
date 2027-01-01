import re,sys
t=open('/workspace/coach-devloop/PLAN.md').read()
parts=re.split(r'(?m)^(?=## \d\. )',t)
n=sys.argv[1]
print(next(p for p in parts if p.startswith('## '+n+'.')).strip())
