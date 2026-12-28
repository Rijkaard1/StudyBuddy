#!/bin/bash
# Runs every test file against its own throwaway server + database. Usage: bash run_all_tests.sh [names...]
cd "$(dirname "$0")"
PY=venv/Scripts/python
declare -A PORTS=( [test_api]=8001 [test_chat]=8002 [test_admin]=8003 [test_throttle]=8004 [test_profile]=8005 [test_delete]=8006 [test_activity]=8007 [test_safety]=8008 [test_friends]=8010 [test_rooms]=8011 )
names=("$@"); [ ${#names[@]} -eq 0 ] && names=(test_api test_admin test_chat test_throttle test_profile test_delete test_activity test_safety test_friends test_rooms)
for n in "${names[@]}"; do
  port=${PORTS[$n]}; db=$n.db; rm -f $db
  DATABASE_URL=sqlite:///./$db ADMIN_ID=admintest ADMIN_PASSWORD=testpass123 $PY -m uvicorn app.main:app --port $port >/tmp/$n.log 2>&1 &
  pid=$!
  for i in $(seq 1 40); do curl -s localhost:$port/health >/dev/null && break; sleep 0.5; done
  out=$($PY $n.py http://127.0.0.1:$port $db 2>&1); rc=$?
  kill $pid 2>/dev/null; wait $pid 2>/dev/null
  echo "== $n: $(echo "$out" | grep -c '^PASS') pass, rc=$rc"; [ $rc -ne 0 ] && echo "$out" | tail -5
  rm -f $db
done
