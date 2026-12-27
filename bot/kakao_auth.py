"""최초 1회: 카카오 refresh_token 발급 (python kakao_auth.py)"""
import urllib.parse
from streak3_bot import load_env, http
import os
load_env(); E = os.environ
redirect = E.get("KAKAO_REDIRECT_URI", "https://localhost")
print("아래 주소를 열고 동의한 뒤, 이동한 주소의 code= 뒤 값을 복사하세요.\n")
print("https://kauth.kakao.com/oauth/authorize?" + urllib.parse.urlencode({"client_id": E["KAKAO_REST_KEY"],
      "redirect_uri": redirect, "response_type": "code", "scope": "talk_message"}))
form = {"grant_type": "authorization_code", "client_id": E["KAKAO_REST_KEY"], "redirect_uri": redirect,
        "code": input("\ncode: ").strip()}
if E.get("KAKAO_CLIENT_SECRET"): form["client_secret"] = E["KAKAO_CLIENT_SECRET"]
print("\n.env 에 넣으세요:\nKAKAO_REFRESH_TOKEN=" + http("POST", "https://kauth.kakao.com/oauth/token", form=form)["refresh_token"])
