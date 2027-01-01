import { Redirect } from 'expo-router';
import { useEffect, useState } from 'react';

import { chamar } from '../api';
import { guardadas } from '../guardadas';

// O servidor diz na página se a sessão vale (rota/web.py); a do Desk não conta, porque o app é de outra pessoa.
const dentro = () => {
  const { rota } = globalThis as { rota?: { csrf?: string | null; desk?: string | null } };
  return Boolean(rota?.csrf && !rota.desk);
};

// O ícone do app abre aqui. Quem está dentro vai para o Início. Quem tem Nota guardada neste aparelho não saiu da conta (o Sair apaga): sem internet, ou
// com a sessão valendo, vai para o Início; com a sessão vencida, entra de novo.
export default function Abrir() {
  const [para, setPara] = useState<'/entrar' | '/inicio' | null>(dentro() ? '/inicio' : typeof caches === 'undefined' ? '/entrar' : null);
  useEffect(() => {
    if (para) return;
    guardadas()
      .then((notas) => (notas.length ? chamar('rota.nucleo.cadastro.meu_cadastro') : Promise.reject(new Error())))
      .then(() => setPara('/inicio'), (x) => setPara(x instanceof TypeError ? '/inicio' : '/entrar'));
  }, []);
  return para ? <Redirect href={para} /> : null;
}
