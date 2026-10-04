import requests, time, sys
for i in range(30):
    try:
        r = requests.get('http://127.0.0.1:5055/health', timeout=2)
        print(r.json())
        sys.exit(0)
    except Exception as e:
        time.sleep(1)
print('DOWN')
sys.exit(1)
