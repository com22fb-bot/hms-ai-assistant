#!/bin/sh
set -e
cd "$(dirname "$0")/.."
mkdir -p e2e/dist
cp e2e/index.html e2e/dist/
./node_modules/.bin/esbuild e2e/harness.tsx --bundle --outfile=e2e/dist/harness.js --alias:@=./ --alias:@/lib/supabase=./e2e/supabaseStub.ts --jsx=automatic --define:process.env.NODE_ENV='"development"' --loader:.css=css
cat app/globals.css app/approved-ui.css app/donexto-skin.css app/modal-close.css app/floating-notices.css components/import-status-panel.css components/guided-import.css components/hms-mobile-shell.css components/import-responsive.css > e2e/dist/harness.css
cat components/nucleo/nucleo.css components/nucleo/shell.css e2e/dist/harness.css > e2e/dist/devices.css

./node_modules/.bin/esbuild e2e/cases-harness.tsx --alias:next/font/google=./e2e/fontStub.ts --define:process.env='{}' --bundle --outfile=e2e/dist/cases.js --alias:@=./ --alias:@/lib/supabase=./e2e/supabaseStub.ts --jsx=automatic --define:process.env.NODE_ENV='"development"' --loader:.css=css
cat e2e/dist/devices.css app/cases.css components/nucleo/dashboard-ac.css > e2e/dist/cases.css

./node_modules/.bin/esbuild e2e/floating-harness.tsx --alias:next/font/google=./e2e/fontStub.ts --define:process.env='{}' --bundle --outfile=e2e/dist/floating.js --alias:@=./ --alias:@/lib/supabase=./e2e/supabaseStub.ts --jsx=automatic --loader:.css=css
cp e2e/dist/cases.css e2e/dist/floating.css
