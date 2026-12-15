"""Diagnose all configured LLM providers, live quotas, and local rate limits without printing secrets."""
import json
import os
from urllib.parse import urlparse

import httpx

from app import config  # noqa: F401  # loads .env if present
from app.assistant import check_response, configured_providers
from app.limits import provider_status_summary


def _print_ratelimit_headers(headers):
    interesting = {
        k: v for k, v in headers.items()
        if any(tok in k.lower() for tok in ("ratelimit", "retry-after", "quota", "credit", "remaining"))
    }
    if interesting:
        print("  API hız/kota başlıkları:", json.dumps(interesting, ensure_ascii=False))


def _check_evren_quota(base, key):
    try:
        resp = httpx.get(base + "/quota", headers={"Authorization": f"Bearer {key}"}, timeout=20)
        if not resp.is_error:
            print("  EVREN canlı /v1/quota:", json.dumps(resp.json(), ensure_ascii=False))
        else:
            print(f"  EVREN /v1/quota yanıtı: HTTP {resp.status_code}")
    except (ValueError, httpx.HTTPError) as exc:
        print("  EVREN /v1/quota okunamadı:", str(exc).replace(key, "[GİZLİ]"))


def main():
    providers = configured_providers()
    if not providers:
        print("Eksik ortam ayarı. .env içine NFL_EVREN_API_KEY / NFL_NVIDIA_API_KEY veya "
              "NFL_LLM_API_KEY + NFL_LLM_MODEL ekleyin.")
        return

    print("Proxy ortam ayarı:", any(os.environ.get(k) for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")))
    status_by_name = {s["provider"]: s for s in provider_status_summary(providers)}

    for idx, provider in enumerate(providers, start=1):
        role = "BİRİNCİL" if idx == 1 else f"YEDEK #{idx - 1} (Failover)"
        key = provider["api_key"]
        base = provider["base_url"]
        model = provider["model"]
        st_row = status_by_name[provider["name"]]
        print(f"\n[{idx}] {provider['label']} ({role})")
        print(f"  Sunucu: {urlparse(base).hostname}")
        print(f"  Model: {model}")
        print("  Anahtar: tanımlı (gizlendi)")
        print(
            f"  Yerel limit durumu: {st_row['status']} | "
            f"RPM: {st_row['rpm_used']}/{st_row['rpm_limit']} | "
            f"Günlük token: {st_row['tokens_used']:,}/{st_row['daily_token_limit']:,}"
        )
        try:
            response = httpx.get(base + "/models", headers={"Authorization": f"Bearer {key}"}, timeout=30)
            _print_ratelimit_headers(response.headers)
            check_response(response, key)
            models = response.json().get("data", [])
            ids = [m.get("id", "") for m in models]
            normalized_ids = {item.removeprefix("models/") for item in ids}
            print(f"  Model listesi: başarılı ({len(ids)} model)")
            print("  Seçilen model listede:", model.removeprefix("models/") in normalized_ids)
            for entry in models:
                if entry.get("id", "").removeprefix("models/") == model.removeprefix("models/"):
                    for field in ("capabilities", "pricing", "context_length"):
                        if field in entry:
                            print(f"  {field}: {entry[field]}")
        except (ValueError, httpx.HTTPError) as exc:
            print("  Hata:", str(exc).replace(key, "[GİZLİ]"))

        if provider["name"] == "evren":
            _check_evren_quota(base, key)


if __name__ == "__main__":
    main()
