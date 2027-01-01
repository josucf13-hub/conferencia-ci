// "O que você precisa para emitir": o que a pessoa precisa para emitir, igual no Início, em Eu e no menu. Quem responde é o
// servidor (rota/emissor/prontidao.py), com as regras da emissão; aqui só se compara o aparelho e se escreve cada linha.
import { useEffect, useState, type ReactNode } from 'react';

import { chamar } from './api';
import { chavePublica } from './aparelho';
import type { NomeIcone } from './icones';
import { data, LinhaLink, Lista } from './pecas';
import { useVez } from './sinal';
import { estado, noEstado } from './ufs';
import { porque } from './mensagem';

export type Falta = 'certificado' | 'vinculo' | 'suspensao' | 'plano' | 'emitente' | 'estado' | 'rntrc' | 'caminhao' | 'permissao';
export type Prontidao = {
  pode: boolean;
  emite?: boolean; // false: só dirige, administra Entidade ou é contador; nada do que falta é com ele
  falta: Falta[];
  nome?: string | null;
  caminho?: string | null;
  da_empresa?: boolean; // emite com o CNPJ, o RNTRC e a frota da Empresa, que mudam na tela dela
  cnta_ativa?: boolean;
  caminhoes?: number; // com mais de um, ele diz quem dirige em cada frete (#112)
  emitente?: { cnpj?: string; razao_social?: string } | null;
  certificado?: { situacao: string; validade: string; em_dia: boolean } | null;
  liberacao?: { situacao: string | null; uf: string | null; liberado: boolean } | null; // só com o certificado em dia
  aparelho?: string | null; // a chave pública do que emite
};

export const lerProntidao = (): Promise<Prontidao> => chamar('rota.emissor.prontidao.posso_emitir');

/** O que falta do cadastro para guardar uma Nota: ele inteiro, só o RNTRC ou só o caminhão. Quem é da Empresa usa o dela. */
export const faltaNoCadastro = (posso?: Prontidao): { ver?: 'rntrc' | 'caminhao' } | undefined => {
  if (!posso || posso.da_empresa) return undefined;
  if (!posso.caminho) return {};
  const ver = (['rntrc', 'caminhao'] as const).find((x) => posso.falta.includes(x));
  return ver && { ver };
};

export function useParaEmitir() {
  const [posso, setPosso] = useState<Prontidao>();
  const [minha, setMinha] = useState<string>(); // a chave deste aparelho
  const [erro, setErro] = useState('');
  const vez = useVez();

  useEffect(() => {
    lerProntidao().then(setPosso, (e) => setErro(porque(e)));
    chavePublica().then(setMinha, () => undefined);
  }, [vez]);

  // undefined: nenhum aparelho emite ainda, ou não deu para ler
  const esteEmite = posso?.aparelho ? posso.aparelho === minha : undefined;
  return { posso, esteEmite, erro, setErro, soCpf: posso?.caminho === 'CNTA' };
}

// O que falta e não tem linha própria na lista: aparece só enquanto falta.
const SO_QUANDO_FALTA: Partial<Record<Falta, [icone: NomeIcone, titulo: string, sub: string, href: string]>> = {
  suspensao: ['octagon-alert', 'Emissão suspensa', 'Veja o motivo e como recorrer', '/documentos'],
  emitente: ['file-pen', 'Dados do emitente', 'Falta o regime, a inscrição estadual ou o endereço', '/documentos'],
  rntrc: ['id-card', 'RNTRC', 'Falta informar o número', '/documentos?ver=rntrc'],
  caminhao: ['truck', 'Caminhão', 'Falta cadastrar um', '/documentos?ver=caminhao'],
  permissao: ['users', 'Permissão para emitir', 'Quem libera é o Gestor da Empresa', '/empresa'],
};

/** `children`: outras linhas da mesma lista, com a mesma divisória. */
export function ParaEmitir({ de, children }: { de: ReturnType<typeof useParaEmitir>; children?: ReactNode }) {
  const { posso, esteEmite, soCpf } = de;
  const { certificado: c, liberacao, cnta_ativa: aberta } = posso ?? {};
  const da = (href: string) => (posso?.da_empresa ? '/empresa' : href);
  // Com CNPJ e sem o caminhão, o cadastro guiado abre no passo dele (documentos.tsx).
  const noCadastro = posso?.caminho === 'Certificado próprio' ? '/documentos?passo=3' : undefined;
  const semVinculo = Boolean(posso?.falta.includes('vinculo'));
  return (
    <Lista>
      {soCpf ? (
        <LinhaLink icone="id-card" titulo="Só com CPF" sub={!aberta ? 'Entre cidades, pela Nota Fiscal Fácil' : semVinculo ? 'Falta o vínculo com a CNTA' : 'Vínculo com a CNTA em dia'} tom={semVinculo ? 'aviso' : 'ok'} href="/documentos" />
      ) : posso ? ( // sem sinal não se sabe nem se a pessoa usa A1
        <LinhaLink
          icone="key-round"
          titulo={c?.em_dia ? 'Certificado A1 em dia' : 'Certificado A1'}
          sub={c ? (c.em_dia ? `Vale até ${data(c.validade)}` : `${c.situacao}, vale até ${data(c.validade)}`) : 'Ainda não enviado'}
          tom={c ? (c.em_dia ? 'ok' : 'aviso') : undefined}
          href={da('/documentos?ver=certificado')}
        />
      ) : null}
      {liberacao ? (
        <LinhaLink
          icone="map-pin"
          titulo={liberacao.situacao === 'Liberado' && liberacao.uf ? `${estado(liberacao.uf)} liberou o seu CNPJ` : 'Liberação no estado'}
          sub={liberacao.situacao === 'Liberado' ? 'Pode emitir CT-e e MDF-e' : liberacao.situacao ? `${liberacao.situacao}${liberacao.uf ? ` ${noEstado(liberacao.uf)}` : ''}` : 'Ver o passo a passo'}
          tom={liberacao.situacao === 'Liberado' ? 'ok' : liberacao.situacao ? 'aviso' : undefined}
          href={da('/documentos?ver=estado')}
        />
      ) : null}
      {posso?.falta.map((qual) => {
        const linha = SO_QUANDO_FALTA[qual];
        return linha ? <LinhaLink key={qual} icone={linha[0]} titulo={linha[1]} sub={linha[2]} tom="aviso" href={da((qual === 'caminhao' && noCadastro) || linha[3])} /> : null;
      })}
      {esteEmite === undefined ? null : (
        <LinhaLink
          icone="smartphone"
          titulo={esteEmite ? 'Este aparelho emite' : 'Este aparelho só mostra as Notas'}
          sub={esteEmite ? 'Outros aparelhos só leem' : 'Toque para emitir por aqui'}
          tom={esteEmite ? 'ok' : 'aviso'}
          href="/documentos?ver=aparelho"
        />
      )}
      {children}
    </Lista>
  );
}
