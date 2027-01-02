import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, Escolha, useAcao } from './componentes';
import { dia, quando } from './frete';
import { Aviso, botoes, daEscolha, e, Lista, Placa, Selo, Texto, type Tom } from './pecas';
import { useNaVolta } from './reler';

// Formatos de rota.frete.moderacao (rota/frete/test_moderacao.py).
type Bloqueio = {
  name: string;
  motivo: string;
  descricao: string;
  vale_em: string | null;
  recurso_ate: string;
  em_vigor: boolean;
  da_empresa: boolean;
  pode_recorrer: boolean;
  recurso: { situacao: 'Aberta' | 'Mantido'; decidir_ate: string; resposta: string | null } | null;
};
type Denuncia = {
  name: string;
  rota: string;
  motivo: string;
  situacao: 'Aberta' | 'Procedente' | 'Improcedente';
  decidir_ate: string;
  resposta: string | null;
};
const RESULTADO = { Procedente: 'Denúncia aceita: o anúncio saiu do Mural.', Improcedente: 'O anúncio foi mantido.' };
const MOTIVOS = ['Valor abaixo do piso ou sem valor', 'Dados da carga falsos', 'Golpe ou Empresa falsa', 'Carga perigosa ou proibida', 'Outro'];
const CONTESTAR = 'Se discordar, abra um chamado em Ajuda.';
const DA_DENUNCIA: Record<Denuncia['situacao'], [string, Tom]> = { Aberta: ['Em análise', 'aviso'], Procedente: ['Aceita', 'ok'], Improcedente: ['Anúncio mantido', 'neutro'] };

/** A lista do servidor, relida na volta para a tela. Sem resposta, fica como estava: quem mostra o erro é a tela em volta. */
function useLista<T>(metodo: string) {
  const [lista, setLista] = useState<T[]>([]);
  const vez = useRef(0); // a leitura que ficou para trás não passa por cima da resposta de uma ação
  const ler = useCallback(async () => {
    const esta = ++vez.current;
    const nova = await chamar(`rota.frete.moderacao.${metodo}`).catch(() => undefined);
    if (nova && esta === vez.current) setLista(nova);
  }, [metodo]);
  useEffect(() => void ler(), [ler]);
  useNaVolta(ler);
  const mostrar = (nova: T[]) => {
    vez.current++;
    setLista(nova);
  };
  return [lista, mostrar] as const;
}

/** O bloqueio de Frete novo pela plataforma (#98): o motivo, desde quando vale, o que continua e o recurso em até 7 dias. */
export function Bloqueios() {
  const [lista, mostrar] = useLista<Bloqueio>('meus_bloqueios');
  return lista.map((b) => <UmBloqueio key={b.name} b={b} varios={lista.length > 1} mostrar={mostrar} />);
}

function UmBloqueio({ b, varios, mostrar }: { b: Bloqueio; varios: boolean; mostrar: (lista: Bloqueio[]) => void }) {
  const [texto, setTexto] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const nome = (visivel: string) => (varios ? `${visivel}, bloqueio ${b.da_empresa ? 'da sua Empresa' : 'do seu CPF'}: ${b.motivo}` : visivel);
  const recorrer = () => agir(async () => mostrar(await chamar('rota.frete.moderacao.recorrer', { bloqueio: b.name, texto })));
  return (
    <View role="region" aria-label="Bloqueio de Frete novo">
      <Placa titulo={b.em_vigor ? 'Frete novo bloqueado' : 'Aviso de bloqueio de Frete novo'}>
        <Selo texto={b.em_vigor ? 'Bloqueado' : 'Ainda não vale'} tom={b.em_vigor ? 'erro' : 'aviso'} />
        <Texto>
          {`${b.da_empresa ? 'A sua Empresa' : 'Você'} não pode pegar nem publicar Frete novo${b.em_vigor ? '' : b.vale_em ? ` a partir de ${dia(b.vale_em)}, se não houver recurso antes` : ' se a plataforma negar o recurso'}. Motivo: ${b.motivo}.`}
        </Texto>
        <Texto>{b.descricao}</Texto>
        <Texto>Viagem em curso, emissão e Frete externo continuam.</Texto>
        {b.recurso?.situacao === 'Aberta' && <Texto>{`Recurso enviado. A plataforma decide até ${dia(b.recurso.decidir_ate)}.`}</Texto>}
        {b.recurso?.situacao === 'Mantido' && <Texto>{`Recurso negado. ${b.recurso.resposta}`}</Texto>}
        {b.pode_recorrer && (
          <>
            <Texto>{`Você pode recorrer até ${dia(b.recurso_ate)}.`}</Texto>
            <Campo e={botoes} rotulo="Seu recurso" aria-label={nome('Seu recurso')} valor={texto} mudar={setTexto} linhas />
            <Aviso texto={erro} />
            <Botao e={botoes} secundario texto="Enviar recurso" nome={nome('Enviar recurso')} acao={recorrer} ocupado={ocupado} />
          </>
        )}
      </Placa>
    </View>
  );
}

/** As denúncias de quem está logado e o resultado de cada uma (#98). */
export function MinhasDenuncias() {
  const [lista] = useLista<Denuncia>('minhas_denuncias');
  if (!lista.length) return null;
  return (
    <Placa titulo="Minhas denúncias">
      <Lista>
        {lista.map((d) => (
          <View key={d.name} role="article" aria-label={`Denúncia: ${d.rota}`} style={{ gap: 6 }}>
            <View style={e.entre}>
              <Text style={[e.forte, e.divideLinha]}>{d.rota}</Text>
              <Selo texto={DA_DENUNCIA[d.situacao][0]} tom={DA_DENUNCIA[d.situacao][1]} />
            </View>
            <Texto apoio>{d.motivo}</Texto>
            <Texto apoio>{d.situacao === 'Aberta' ? `Em análise. A plataforma decide até ${quando(d.decidir_ate)}.` : `${RESULTADO[d.situacao]} ${d.resposta} ${CONTESTAR}`}</Texto>
          </View>
        ))}
      </Lista>
    </Placa>
  );
}

/** Denunciar o anúncio, no Detalhe da Carga (#98). A Empresa não fica sabendo quem denunciou. O botão cheio é o da Carga. */
export function Denunciar({ carga }: { carga: string }) {
  const [aberto, setAberto] = useState(false);
  const [motivo, setMotivo] = useState('');
  const [relato, setRelato] = useState('');
  const [prazo, setPrazo] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const enviar = () => agir(async () => {
    if (!motivo) throw new Error('Escolha o motivo.');
    const lista: Denuncia[] = await chamar('rota.frete.moderacao.denunciar', { carga, motivo, relato });
    setPrazo(quando(lista[0].decidir_ate));
  });

  if (prazo) return <Aviso tom="ok" texto={`Denúncia recebida. A plataforma decide até ${prazo}. O resultado chega por e-mail e na tela Frete.`} />;
  if (!aberto) return <Botao e={botoes} secundario icone="flag" texto="Denunciar este anúncio" acao={() => setAberto(true)} />;
  return (
    <View style={{ gap: 14 }}>
      <Text role="heading" aria-level={3} style={e.forte}>Denunciar este anúncio</Text>
      <Texto>A Empresa não fica sabendo quem denunciou.</Texto>
      <Escolha e={daEscolha} rotulo="Motivo da denúncia" opcoes={Object.fromEntries(MOTIVOS.map((m) => [m, m]))} valor={motivo} mudar={setMotivo} />
      <Campo e={botoes} rotulo="O que está errado" valor={relato} mudar={setRelato} linhas />
      <Aviso texto={erro} />
      <Botao e={botoes} secundario texto="Enviar denúncia" acao={enviar} ocupado={ocupado} />
    </View>
  );
}
