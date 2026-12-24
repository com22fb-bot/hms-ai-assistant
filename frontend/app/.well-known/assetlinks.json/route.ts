import { NextResponse } from "next/server";
import { buildAssetLinksPayload } from "@/lib/nucleo/paqueteF";

export const dynamic = "force-dynamic";

export function GET() {
  const payload = buildAssetLinksPayload(
    process.env.ANDROID_APP_PACKAGE_NAME,
    process.env.ANDROID_PLAY_SIGNING_SHA256,
  );
  return NextResponse.json(payload, {
    status: 200,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "public, max-age=300",
    },
  });
}
