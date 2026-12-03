from __future__ import annotations

from app.code_extractor import extract_verification_codes


def test_extract_english_and_chinese_otps():
    res1 = extract_verification_codes(
        subject="Your OpenAI verification code is 482910",
        from_text="noreply@openai.com",
        body_text="Use code 482910 to verify your login within 10 minutes.",
    )
    assert res1
    assert res1[0]["code"] == "482910"

    res2 = extract_verification_codes(
        subject="【阿里云】安全验证码",
        from_text="notice@aliyun.com",
        body_text="您的动态验证码为：739204，5分钟内有效，请勿泄露给他人。",
    )
    assert res2
    assert res2[0]["code"] == "739204"

    res3 = extract_verification_codes(
        subject="Sign-in code",
        from_text="security@github.com",
        body_text="Enter the 8-digit verification code: 84920173",
    )
    assert res3
    assert res3[0]["code"] == "84920173"


def test_ignore_years_dates_and_non_code_noise():
    res = extract_verification_codes(
        subject="Monthly Invoice 2026",
        from_text="billing@example.com",
        body_text="Thank you for your payment on 2026-12-03. Copyright 2026 Example Inc. IP 192.168.1.100.",
    )
    codes = [item["code"] for item in res]
    assert "2026" not in codes
    assert "192" not in codes
