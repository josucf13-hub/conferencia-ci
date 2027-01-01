import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';

// Os testes mudam os dados (emitem, cancelam, excluem a conta): cada rodada começa do seed.
export default function semear() {
  execFileSync(resolve(__dirname, '../../dev/wt'), ['semear', process.env.E2E_PORTA ?? '8102'], { stdio: 'inherit' });
}
