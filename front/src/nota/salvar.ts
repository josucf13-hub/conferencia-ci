// Salvar a Nota. Sem sinal, a Nota nova fica guardada só neste aparelho e sobe sozinha quando o sinal voltar
// (sem-sinal.tsx); a Nota que já está no servidor mostra o erro.
import { router, useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';

import { chamar, SemSessao } from '../api';
import { lerDaNota, segurar, semSinal } from '../rascunho';
import { guardar, listar, remover, type Rascunho } from '../rascunho-guardado';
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
      const acabou = err instanceof SemSessao; // guarda também: abrir o e-mail do código pode fechar o app
      if (nota || !(semSinal(err) || acabou)) throw err;
      await guardar(id, linhas ? { ...corpo, linhas_danfe: linhas } : corpo, formulario); // o aparelho sobe sozinho quando o sinal voltar (sem-sinal.tsx)
      conhecido.current = JSON.stringify(formulario);
      setGuardado(conhecido.current);
      setGuardadoAs(new Date().toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' }));
      refazer();
      if (acabou) throw err;
    }
  }

  return { guardadoAs, salvar };
}

/**
 * O que a pessoa digita numa Nota que já está na conta fica neste aparelho até o Conferir, e volta quando ela reabre.
 * nota: a que está em edição. nome: o do link, quando a Nota foi aberta (e não criada agora nesta tela).
 */
export function useDigitado(nome: string | undefined, nota: Nota | undefined, estado: Record<string, unknown>, reboques: string[], repor: (achado: Rascunho) => void) {
  const texto = JSON.stringify(estado); // sem os reboques: a frota os preenche depois, sem ninguém digitar
  const lida = useRef<{ nota?: Nota; texto?: string }>({});
  const fila = useRef<Promise<unknown>>(Promise.resolve()); // um por vez: o guardar atrasado não volta depois do remover
  useEffect(() => {
    if (!nota) return;
    const naFila = (acao: () => Promise<unknown>) => void (fila.current = fila.current.then(acao).catch(() => undefined));
    const nova = lida.current.nota !== nota;
    const abriu = nova && !lida.current.nota && nome;
    if (nova) lida.current = { nota, texto };
    if (abriu) {
      naFila(async () => {
        const achado = await lerDaNota(nota.name);
        if (achado?.corpo.modified === nota.modified) repor(achado!);
        else if (achado) await remover(nota.name); // a Nota mudou depois, em outro lugar: vale a da conta
      });
    } else if (texto === lida.current.texto) naFila(() => remover(nota.name));
    else naFila(() => guardar(nota.name, { nota: nota.name, modified: nota.modified }, { ...estado, reboques }));
  }, [nota, texto, reboques]);
}

const PREENCHIDO = ['origem_municipio', 'destino_municipio', 'produto', 'valor_carga', 'peso', 'valor_frete'];
/**
 * A Nota nova que ainda não foi ao Conferir: o que a pessoa digitou fica neste aparelho, uma por vez, e a tela oferece
 * continuar. `onde`: a dela ou a preparada para o TAC. `nova`: não está na conta nem guardada como rascunho sem sinal.
 * Devolve a que ficou de antes, até a pessoa mexer nesta.
 */
export function useNotaNova(onde: string, nova: boolean, estado: Record<string, unknown>, reboques: string[]) {
  const [parada, setParada] = useState<Rascunho>();
  const { campos, remetente, destinatario, tomador, chaves } = estado as { campos: Record<string, string>; [parte: string]: unknown };
  const digitado = JSON.stringify([PREENCHIDO.map((c) => campos[c] || ''), remetente, destinatario, tomador, chaves]); // sem o que a frota preenche sozinha
  const vazio = useRef(digitado);
  const comecouAqui = useRef(nova); // a tela de uma Nota da conta não mexe na que ficou no meio
  const fila = useRef<Promise<unknown>>(Promise.resolve());
  const texto = JSON.stringify(estado);
  const naFila = (acao: () => Promise<unknown>) => void (fila.current = fila.current.then(acao).catch(() => undefined));
  useEffect(() => void (nova && lerDaNota(onde).then(setParada, () => undefined)), []);
  useEffect(() => {
    if (!comecouAqui.current || digitado === vazio.current) return;
    setParada(undefined);
    comecouAqui.current = nova; // foi para a conta: sai uma vez, e a próxima Nota nova já pode ser outra
    naFila(() => (nova ? guardar(onde, { nota: onde }, { ...estado, reboques }) : remover(onde)));
  }, [nova, texto, reboques]);
  return parada;
}
