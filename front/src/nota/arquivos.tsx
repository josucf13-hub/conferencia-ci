// Os arquivos da Nota para compartilhar com o tomador e o contador (#67): DACTE, DAMDFE, os XML com protocolo, os XML
// dos eventos e a trava legal (na tela, "Guardar por mais tempo") quando há processo pendente. Antes ficavam na lista Minhas notas.
import { useEffect, useState } from 'react';
import { Platform, Text } from 'react-native';

import { chamar } from '../api';
import { compartilhar, verPdf } from '../compartilhar';
import { ComPergunta } from '../com-pergunta';
import { Botao, Campo } from '../componentes';
import { dia } from '../data';
import { Aviso, botoes, data, e, LinhaLink, Lista, Placa, Texto } from '../pecas';
import { semSinal } from '../rascunho';
import { useVez } from '../sinal';
import { PDF, urlDe, type Nota } from './comum';
import { urlDoPdf } from './copia';
import { porque } from '../mensagem';

// O nome fiscal do PDF fica embaixo, para quem o pedir por ele.
const DE_QUE: Record<string, string> = { 'CT-e': 'do frete', 'MDF-e': 'da viagem', 'NFS-e': 'da nota de serviço' };

type Documento = { tipo: string; situacao: string; chave: string; grupo?: string | null };
type Evento = { name: string; descricao: string; tipo_evento: string; chave: string; sequencia: number };
type Arquivos = { name: string; trava_legal: 0 | 1; guardar_ate: string | null; processo?: string | null; guardar_ate_sem_trava?: string | null; documentos: Documento[]; eventos: Evento[] };

const API = '/api/method/rota.emissor';
const COM_PROTOCOLO = ['Autorizado', 'Encerrado', 'Cancelado']; // os que a SEFAZ autorizou um dia (#67)
const EVENTO: Record<string, string> = {
  Cancelar: 'do cancelamento', Encerrar: 'do encerramento', 'Incluir condutor': 'da inclusão de condutor', 'Carta de correção': 'da carta de correção',
};

/** `versao` muda quando a Nota muda (emitiu, cancelou, encerrou), para ler de novo. `documentos`: os da Nota na tela, que
 * no app instalado dizem o que abre sem sinal. */
export function ArquivosDaNota({ nota, versao, documentos }: { nota: string; versao?: string; documentos: Nota['documentos'] }) {
  const [a, setA] = useState<Arquivos>();
  const [travando, setTravando] = useState(false);
  const [motivo, setMotivo] = useState('');
  const [aviso, setAviso] = useState('');
  const [erro, setErro] = useState('');
  const [semRede, setSemRede] = useState(false);
  const vez = useVez();

  async function agir(acao: () => Promise<unknown>) {
    setErro('');
    setAviso('');
    try {
      await acao();
    } catch (x) {
      setErro(porque(x));
    }
  }

  useEffect(() => {
    agir(async () => {
      try {
        setA(await chamar(`rota.emissor.notas.da_nota?nota=${encodeURIComponent(nota)}`));
      } catch (x) {
        setSemRede(semSinal(x));
        throw x;
      }
    });
  }, [nota, versao, vez]);

  if (!a?.documentos) {
    const valendo = documentos.filter((d) => d.situacao === 'Autorizado');
    if (Platform.OS === 'web' || !semRede || !valendo.length) return <Aviso texto={erro} />;
    return (
      <Placa titulo="PDF desta Nota">
        <Texto apoio>Sem internet, só abrem os PDF guardados neste aparelho.</Texto>
        <Aviso texto={erro} />
        <Lista>
          {valendo.map((d) => (
            <LinhaLink key={d.chave} icone="files" titulo={`Abrir ${PDF[d.tipo]}`} sub={d.numero ? `Número ${d.numero}` : undefined}
              acao={() => agir(() => verPdf(urlDoPdf(nota, d, valendo), `${PDF[d.tipo]}-${d.chave}.pdf`, 'application/pdf'))} />
          ))}
        </Lista>
      </Placa>
    );
  }
  const docs = a.documentos.filter((d) => COM_PROTOCOLO.includes(d.situacao)); // o mesmo que emissao.baixar aceita
  if (!docs.length && !a.eventos.length && !a.trava_legal) return null;

  const enviar = (url: string, nome: string, tipo: string) =>
    agir(async () => {
      if ((await compartilhar(url, nome, tipo)) === 'baixado') setAviso(`${nome.replace(/-\w{44}/, '')} baixado.`);
    });
  const repetido = (d: Documento) => docs.filter((x) => x.tipo === d.tipo).length > 1; // como em nota/qr-da-nota.tsx
  // Com várias entregas há um CT-e para cada uma e um MDF-e por estado, e o botão diz de qual é.
  const daEntrega = (d?: Documento) => {
    if (!d?.grupo || !repetido(d)) return '';
    if (d.tipo === 'CT-e') return ` da entrega ${d.grupo}`;
    const [uf, coleta] = d.grupo.split('/'); // o MDF-e é um por estado de descarga, refeito a cada coleta (nota.py, ufs_de_descarga)
    return ` de ${uf}${coleta && docs.some((x) => x !== d && x.tipo === d.tipo && x.grupo?.split('/')[0] === uf) ? `, coleta ${coleta}` : ''}`;
  };
  const documento = (d: Documento, formato: 'pdf' | 'xml') =>
    enviar(
      formato === 'xml' ? urlDe(a.name, d.tipo, 'xml', d.chave) : urlDoPdf(a.name, d, a.documentos.filter((x) => x.situacao === 'Autorizado')),
      formato === 'xml' ? `${d.tipo.replace('-', '')}-${d.chave}.xml` : `${PDF[d.tipo]}-${d.chave}.pdf`,
      formato === 'xml' ? 'application/xml' : 'application/pdf',
    );
  const rotuloDoEvento = (ev: Evento) => {
    const doc = a.documentos.find((d) => d.chave === ev.chave);
    const qual = ev.descricao === 'Cancelar' && doc ? ` ${DE_QUE[doc.tipo]}` : ''; // os dois cancelamentos (CT-e e MDF-e) não podem ter o mesmo nome
    return `XML ${EVENTO[ev.descricao] ?? `do evento ${ev.descricao}`}${qual}${daEntrega(doc)}${ev.sequencia > 1 ? ` (${ev.sequencia}ª)` : ''}`;
  };
  const trava = (marcar: boolean) =>
    agir(async () => {
      setA(await chamar('rota.emissor.notas.trava_legal', { nota: a.name, marcar: marcar ? 1 : 0, motivo }));
      setTravando(false);
      setMotivo('');
    });

  const ate = a.guardar_ate_sem_trava;
  const semTrava = !ate ? 'Os arquivos voltam ao prazo normal.'
    : ate < dia() ? `O prazo normal acabou em ${data(ate)}, e os arquivos podem ser apagados.` : `Os arquivos ficam guardados até ${data(ate)}.`;

  return (
    <Placa titulo="Mandar PDF ou XML">
      <Texto apoio>Para quem paga o frete e o contador.</Texto>
      <Aviso texto={erro} />
      <Aviso texto={aviso} tom="ok" />
      <Lista>
        {[
          ...docs.flatMap((d) => [
            d.situacao === 'Autorizado' || (d.tipo === 'NFS-e' && d.situacao === 'Cancelado') // a cancelada sai com a marca CANCELADA
              ? <LinhaLink key={`pdf-${d.chave}`} icone="files" titulo={`PDF ${DE_QUE[d.tipo]}${daEntrega(d)}${d.situacao === 'Cancelado' ? ' cancelada' : ''}`} sub={PDF[d.tipo]} acao={() => documento(d, 'pdf')} /> : null,
            <LinhaLink
              key={`xml-${d.chave}`}
              icone="share-2"
              titulo={`XML ${DE_QUE[d.tipo]}${daEntrega(d)}`}
              sub={`${d.tipo}${d.situacao === 'Cancelado' ? ' cancelado' : ''}`}
              acao={() => documento(d, 'xml')}
            />,
          ]),
          ...a.eventos.map((ev) => (
            <LinhaLink
              key={ev.name}
              icone="share-2"
              titulo={rotuloDoEvento(ev)}
              sub={ev.descricao === 'Encerrar' ? 'Prova de que a viagem acabou' : a.documentos.find((d) => d.chave === ev.chave)?.tipo}
              acao={() =>
                enviar(
                  `${API}.notas.baixar_evento?nota=${encodeURIComponent(a.name)}&evento=${encodeURIComponent(ev.name)}`,
                  `procEvento-${ev.tipo_evento}-${ev.chave}-${ev.sequencia}.xml`,
                  'application/xml',
                )
              }
            />
          )),
        ]}
      </Lista>
      {a.trava_legal ? (
        <>
          <Text style={e.forte}>Guardados até o processo acabar</Text>
          {a.processo ? <Texto>{a.processo}</Texto> : null}
          <ComPergunta botao nome="O processo acabou" depois={semTrava} acao={() => trava(false)} />
        </>
      ) : (
        <>
          {a.guardar_ate ? <Texto apoio>{`Os XML ficam guardados até ${data(a.guardar_ate)}.`}</Texto> : null}
          {travando ? (
            <>
              <Texto>Use só se esta nota está num processo ou numa fiscalização que ainda não terminou. Os arquivos não são apagados até você avisar que acabou.</Texto>
              <Campo e={botoes} rotulo="Número do processo ou nome do órgão" ajuda="Exemplo: Auto de infração 123/2026, SEFAZ de Goiás" valor={motivo} mudar={setMotivo} autoCapitalize="sentences" />
              <Botao e={botoes} texto="Guardar até o processo acabar" acao={() => trava(true)} />
              <Botao e={botoes} secundario texto="Voltar" acao={() => (setTravando(false), setMotivo(''), setErro(''))} />
            </>
          ) : (
            <LinhaLink icone="lock" titulo="Guardar por mais tempo" acao={() => setTravando(true)} />
          )}
        </>
      )}
    </Placa>
  );
}
