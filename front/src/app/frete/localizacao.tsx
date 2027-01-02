import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { Text } from 'react-native';

import { chamar } from '../../api';
import { Botao, useAcao } from '../../componentes';
import { quando } from '../../frete';
import { acertar, desligar, ligada, ligar, mudouOTexto, TEM } from '../../localizacao';
import { TEXTO, TEXTO_DO_EMPREGADO } from '../../localizacao-texto';
import { Aviso, botoes, e, Lista, Placa, Tela as ATela, Titulo } from '../../pecas';
import { abrirViagem } from '../../viagem';

type Consulta = { name: string; quando: string; papel: string; empresa: string; rota: string };
type Tela = { dias: number; empregado: boolean; consultas: Consulta[] };

/** Localização no trajeto (#103): a explicação antes do pedido do sistema, a escolha e quem consultou. */
export default function Localizacao() {
  const [tela, setTela] = useState<Tela>();
  const [sim, setSim] = useState<boolean>();
  const [mudou, setMudou] = useState(false);
  const [resposta, setResposta] = useState('');
  const { erro, ocupado, agir } = useAcao();
  useFocusEffect(useCallback(() => {
    agir(async () => {
      setSim(await ligada());
      setMudou(await mudouOTexto());
      const t: Tela = await chamar('rota.frete.localizacao.tela');
      const velho = await mudouOTexto(t.empregado); // marcado como empregado depois de aceitar o outro texto
      setMudou(velho);
      if (velho) setSim(false);
      setTela(t);
    });
  }, []));

  const empregado = !!tela?.empregado;
  // A escolha vale no aparelho mesmo sem sinal; o registro dela no servidor vai quando der.
  const anotar = (escolha: boolean) => chamar('rota.frete.localizacao.escolher', { ligada: escolha, texto: empregado ? TEXTO_DO_EMPREGADO : TEXTO });
  const concordo = () => agir(async () => {
    await ligar(empregado);
    await anotar(true).catch(async (motivo) => { // sem a prova do aceite, não liga
      await desligar();
      throw motivo;
    });
    setSim(true);
    setMudou(false);
    setResposta('Pronto. Começa quando você registrar Liberado na primeira coleta.');
    await acertar(await abrirViagem(), true);
  });
  const parar = () => agir(async () => {
    await desligar();
    setSim(false);
    setMudou(false);
    setResposta('Parou. O que ainda não tinha sido enviado foi apagado deste aparelho.');
    await anotar(false).catch(() => {});
  });

  const novidade = `${empregado ? 'uma empresa marcou você como motorista empregado. Ela pode perceber que a sua posição não aparece, e compartilhar continua sendo escolha sua. E, ' : ''}se o Frete for cancelado no caminho, o último ponto também mostra até onde o caminhão foi, para a conta do trecho feito.`;
  // O texto é o que a pessoa aceita, palavra por palavra: só o começo de cada frase ganha destaque.
  const ponto = (comeco: string, resto: string) => <Text key={comeco} style={e.texto}><Text style={e.forte}>{comeco}</Text>{resto}</Text>;
  return (
    <ATela estreita>
      <Titulo>Localização no trajeto</Titulo>
          <Aviso texto={mudou ? `A explicação mudou desde que você aceitou. O que é novo: ${novidade} Nada é coletado até você ler e concordar de novo.` : ''} />
          {TEM && sim && <Aviso tom="ok" texto="Você está compartilhando a localização no trajeto." />}
          {!TEM && <Aviso tom="info" texto="Para compartilhar, use o app instalado no celular. Pelo navegador a localização no trajeto não funciona." />}
          {/* A explicação inteira fica à vista, antes do botão: é ela que a pessoa aceita (localizacao-texto.ts). */}
          <Placa titulo="Quer mostrar onde o caminhão está?">
            <Text style={e.texto}>
              Se você concordar, o Fechou Frete coleta a sua localização para mostrar à Empresa do Frete onde a carga está e calcular a hora de chegada, mesmo com o app fechado, em segundo plano ou com a tela apagada.
            </Text>
            {ponto('Se o Frete for cancelado no caminho,', ' o último ponto também mostra até onde o caminhão foi, para a conta do trecho feito.')}
            {ponto('Quando:', ' só da hora em que você registra Liberado na primeira coleta até registrar Cheguei na última entrega. É um ponto a cada 15 minutos ou 5 km. Enquanto isso, o celular mostra um aviso.')}
            {ponto('Quem vê:', ' só a Empresa que contratou este Frete e a Transportadora dele, se houver. Cada consulta aparece aqui embaixo. Não é usada para propaganda.')}
            {ponto('Por quanto tempo:', ` os pontos são apagados ${tela?.dias ?? 30} dias depois da entrega, ou quando terminar uma Ocorrência ou um processo que dependa deles. Sem sinal, ficam cifrados neste aparelho até o envio.`)}
            {empregado
              ? ponto('Compartilhar é escolha sua,', ' também como motorista empregado: a empresa não pode exigir isso pelo app. Sem compartilhar, o app funciona igual. Ele não avisa a empresa da sua escolha, mas ela pode perceber que a sua posição não aparece. Dá para parar a qualquer hora, nesta tela.')
              : ponto('Você escolhe:', ' sem compartilhar, o app funciona igual, e a Empresa não é avisada da sua escolha. Dá para parar a qualquer hora, nesta tela.')}
            <Aviso tom="info" texto={resposta} />
            <Aviso texto={erro} />
            {/* Os dois botões têm o mesmo peso: a escolha é livre. */}
            {TEM && !!tela && sim === false && (
              <>
                <Botao e={botoes} texto="Concordo em compartilhar" ocupado={ocupado} acao={concordo} />
                <Botao e={botoes} texto="Agora não" ocupado={ocupado} acao={() => (mudou ? parar() : setResposta('Tudo certo. Nada é coletado no trajeto, e o app funciona igual.'))} />
              </>
            )}
            {TEM && sim && <Botao e={botoes} secundario texto="Parar de compartilhar" ocupado={ocupado} acao={parar} />}
          </Placa>
          <Placa titulo="Quem consultou">
            {!tela && !erro && <Text style={e.apoio}>Buscando as consultas.</Text>}
            {!!tela && !tela.consultas.length && <Text style={e.apoio}>Ninguém consultou a sua posição nos últimos 6 meses.</Text>}
            {!!tela?.consultas.length && <Lista>{tela.consultas.map((c) => <Text key={c.name} style={e.texto}>{`${quando(c.quando)}: ${c.empresa} (${c.papel}). Frete de ${c.rota}.`}</Text>)}</Lista>}
          </Placa>
    </ATela>
  );
}
