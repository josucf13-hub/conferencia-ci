// A foto da DANFE lida sem sinal (#99): quando o sinal volta, o servidor tira os campos das linhas guardadas e eles
// entram na tela só onde a pessoa ainda não digitou. Ela confere; ao confirmar ou descartar, as linhas saem do aparelho.
import { useEffect } from 'react';

import { lerLinhas } from '../danfe';
import { porque } from '../mensagem';
import { semSinal } from '../rascunho';
import { listar, remover } from '../rascunho-guardado';
import { aoVoltarOSinal } from '../sinal';
import type { Nota } from './comum';
import type { Formulario } from './formulario';

/** `aoLer`: os campos entraram; a tela que dizia "sem sinal" passa a mostrar o que achou. */
export function useLeituraGuardada(f: Formulario, nota?: Nota, aoLer?: () => void) {
  const nome = nota?.name;
  const { linhas, setLinhas, setGuardada, setLeitura, preencher } = f;

  useEffect(() => {
    let vivo = true;
    let lendo = false;
    let aplicada = false; // o sinal que voltar de novo não repõe o que a pessoa já mexeu
    const tentar = async () => {
      if (lendo || aplicada) return;
      lendo = true;
      try {
        const item = nome ? (await listar()).find(({ corpo }) => corpo.sugerir_para === nome) : undefined;
        const paginas = item ? (item.corpo.linhas_danfe as Parameters<typeof lerLinhas>[0]) : linhas;
        if (!paginas || !vivo) return;
        const lida = await lerLinhas(paginas, nome);
        if (!vivo) return;
        if ('duvida' in lida) throw new Error('O código de barras e o número impresso na DANFE não são iguais.'); // na foto nova, a tela pergunta qual vale
        preencher(lida, true);
        if (item) setGuardada(item.id);
        else setLinhas(undefined);
        aplicada = true;
        aoLer?.();
      } catch (erro) {
        if (semSinal(erro) || !vivo) return;
        setLeitura(`${porque(erro)} Mande a foto de novo.`); // o servidor não achou a chave: guardar de nada adianta
        setLinhas(undefined);
        if (nome) for (const { id, corpo } of await listar()) if (corpo.sugerir_para === nome) await remover(id);
      } finally {
        lendo = false;
      }
    };
    void tentar();
    const parar = aoVoltarOSinal(tentar);
    return () => {
      vivo = false;
      parar();
    };
  }, [nome, linhas]);
}
