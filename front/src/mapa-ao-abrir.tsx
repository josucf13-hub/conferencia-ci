import { lazy, useEffect } from 'react';

import type { Props } from './mapa';

/** O mapa e a biblioteca dele só baixam quando a tela o mostra. Sem conseguir baixar, a tela segue sem mapa. */
export const Mapa = lazy(() => import('./mapa').catch(() => ({ default: SemMapa })));

function SemMapa({ falhou }: Props) {
  useEffect(() => void falhou(), []);
  return <></>;
}
