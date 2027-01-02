// A foto da DANFE lida no celular (#99): Vision no iPhone e ML Kit (modelo embutido, script latino) no Android, pelo
// módulo local modules/leitor-danfe. Os dois devolvem o mesmo formato: as linhas com os 4 cantos em pixels, na ordem
// de leitura do texto (a foto deitada ou torta é desentortada no servidor, em danfe.py).
import { requireNativeModule } from 'expo';

import type { Pagina } from './leitor-danfe';

export type { Pagina };

const Leitor = requireNativeModule<{ lerLinhas(uri: string): Promise<Pagina> }>('LeitorDanfe');

export const leitorNoAparelho = true;

export async function lerNoAparelho(uri: string): Promise<Pagina[]> {
  return [await Leitor.lerLinhas(uri)];
}
