// Salvar a Nota. Sem sinal, a Nota nova fica guardada só neste aparelho e sobe sozinha quando o sinal voltar
// (sem-sinal.tsx); a Nota que já está no servidor mostra o erro.
import { router, useFocusEffect } from 'expo-router';
import { useCallback, useRef, useState } from 'react';

import { chamar } from '../api';
import { segurar, semSinal } from '../rascunho';
import { guardar, listar, remover } from '../rascunho-guardado';
import { novoId } from '../servidor';
import { refazer } from '../sinal';
import type { Pagina } from '../leitor-danfe';
import { API, type Nota } from './comum';

/** rascunho: o id de um rascunho deste aparelho aberto de novo. formulario: o que a tela tem agora. */
export function useSalvar(rascunho: string | undefined, formulario: Record<string, unknown>) {
  const [id] = useState(() => rascunho ?? novoId()); // gerado aqui: o servidor cria a Nota uma vez só por ele (#68)
  // O que está guardado neste aparelho; undefined: nada. O reaberto conta como mudado até a pessoa salvar.
  const [guardado, setGuardado] = useState<string | undefined>(rascunho && 'reaberto');
  const [guardadoAs, setGuardadoAs] = useState<string>();

  const mudou = guardado !== undefined && guardado !== JSON.stringify(formulario);
  useFocusEffect(useCallback(() => (mudou ? segurar(id) : undefined), [mudou, id]));

  // Outra tela pode ter aberto e salvado este rascunho enquanto esta ficou montada por baixo. Ao voltar para a frente,
  // se o guardado não é mais o que ela conhece, a tela recarrega: não grava a versão velha por cima da nova.
  const conhecido = useRef<string | undefined>(undefined); // undefined: esta tela não tem nada guardado
  useFocusEffect(
    useCallback(() => {
      if (!rascunho && conhecido.current === undefined) return;
      listar().then((todos) => {
        const agora = JSON.stringify(todos.find((r) => r.id === id)?.formulario ?? null);
        if (conhecido.current === undefined) conhecido.current = agora; // o reaberto, na primeira vez
        else if (conhecido.current !== agora) router.replace(`/nota?rascunho=${id}`);
      }).catch(() => undefined);
    }, [rascunho, id]),
  );

  // salvou roda quando o servidor guardou, antes de a Nota salva voltar à tela. `linhas`: a foto da DANFE lida sem
  // sinal (#99), que segue no rascunho cifrado.
  async function salvar(corpo: Record<string, unknown>, nota: Nota | undefined, salvou: () => void, linhas?: Pagina[]): Promise<Nota | undefined> {
    try {
      const salva = await chamar(`${API}.salvar`, nota ? corpo : { ...corpo, id_local: id });
      conhecido.current = undefined;
      if (guardado !== undefined) {
        await remover(id); // o rascunho guardado sem sinal já subiu
        setGuardado(undefined);
        setGuardadoAs(undefined);
        refazer();
      }
      salvou();
      return salva;
    } catch (err) {
      if (nota || !semSinal(err)) throw err;
      await guardar(id, linhas ? { ...corpo, linhas_danfe: linhas } : corpo, formulario); // o aparelho sobe sozinho quando o sinal voltar (sem-sinal.tsx)
      conhecido.current = JSON.stringify(formulario);
      setGuardado(conhecido.current);
      setGuardadoAs(new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }));
      refazer();
    }
  }

  return { guardadoAs, salvar };
}
