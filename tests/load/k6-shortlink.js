import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://127.0.0.1";
const HOST_HEADER = __ENV.HOST_HEADER || "shortlink.local";

export const options = {
  stages: [
    { duration: "15s", target: 10 },
    { duration: "30s", target: 40 },
    { duration: "30s", target: 80 },
    { duration: "15s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.02"],
    http_req_duration: ["p(95)<400"],
  },
};

export function setup() {
  const params = {
    headers: {
      "Content-Type": "application/json",
      Host: HOST_HEADER,
    },
  };
  const payload = JSON.stringify({
    url: "https://kubernetes.io/docs/home/",
    custom_code: `k6-${Date.now()}`,
  });
  const res = http.post(`${BASE_URL}/api/v1/links`, payload, params);
  check(res, { "seed link created": (r) => r.status === 201 });
  return { code: res.json("code") };
}

export default function (data) {
  const params = {
    headers: { Host: HOST_HEADER },
    redirects: 0,
  };

  const redirectRes = http.get(`${BASE_URL}/${data.code}`, params);
  check(redirectRes, {
    "redirect returns 302": (r) => r.status === 302,
  });

  if (Math.random() < 0.1) {
    const statsRes = http.get(`${BASE_URL}/api/v1/links/${data.code}/stats`, {
      headers: { Host: HOST_HEADER },
    });
    check(statsRes, {
      "stats returns 200": (r) => r.status === 200,
    });
  }

  sleep(0.1);
}
