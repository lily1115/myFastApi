import requests

register_url = 'http://127.0.0.1:8888/register'
data = {'username': 'admin3', 'password': '123456'}
resp = requests.post(register_url, json=data, proxies={"http": None, "https": None})
print('注册结果', resp.text)

login_url = 'http://127.0.0.1:8888/login'
data = {'username': 'admin3', 'password': '123456'}
resp = requests.post(login_url, data=data, proxies={"http": None, "https": None})
print('登录结果', resp.text)

access_token, token_type = resp.json()['access_token'], resp.json()['token_type']

need_auth_url = 'http://127.0.0.1:8888/user/me'
headers = {
    'accept': 'application/json, text/plain, */*',
}
resp = requests.get(need_auth_url, headers=headers, proxies={"http": None, "https": None})
print('不带token访问url', resp.text)

headers['Authorization'] = f'{token_type} {access_token}'
resp = requests.get(need_auth_url, headers=headers, proxies={"http": None, "https": None})
print('带token访问url', resp.text)

# curl -X POST http://localhost:8888/login \
#   -d "username=admin&password=123456"
# {"access_token":"eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyIjoiYWRtaW4iLCJleHAiOjE3ODAzMDM5MjV9.gscPlWeinIOhzcgDAlScTljYHMdj4waFKB66luyq4wg","token_type":"bearer"}

# curl http://localhost:8888/user/me \
  # -H "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyIjoiYWRtaW4iLCJleHAiOjE3ODAzMDM5MjV9.gscPlWeinIOhzcgDAlScTljYHMdj4waFKB66luyq4wg"