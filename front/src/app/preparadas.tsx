// Notas preparadas da Empresa (#88): as que ela mandou a quem contrata, com a situação e a devolução.
// Cada uma abre em /preparada; o PDF e o XML de cada frete saem na tela Notas, que lista só as Notas dela.
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { chamar } from '../api';
import { Carregando, OssoNotas } from '../carregando';
import { Aviso, BotaoLink, CartoesDeNota, documento, e, LinhaNota, LinkTexto, Placa, Tela, Texto, Titulo, type ResumoDaNota } from '../pecas';
import { porque } from '../mensagem';

type Item = ResumoDaNota & { preparo: string; preparo_motivo?: string; tac_documento: string };

export default function NotasPreparadas() {
  const [itens, setItens] = useState<Item[] | null>(null);
  const [erro, setErro] = useState('');

  useEffect(() => {
    chamar('rota.emissor.preparada.listar').then(setItens, (e) => setErro(porque(e)));
  }, []);

  return (
    <Tela>
      <View style={e.entre}>
        <Titulo>Notas preparadas</Titulo>
        <BotaoLink href={{ pathname: '/nota', params: { preparar: '1' } }} texto="Nova Nota preparada" />
      </View>
      <Texto>Preencha o frete, o CIOT e o seguro. O TAC recebe um link, confere e emite; ele muda só o veículo, o percurso e a conta ou o PIX em que recebe, e você recebe um aviso se ele trocar a conta.</Texto>
      <Aviso texto={erro} />
      <View style={e.cartoes}>
        <CartoesDeNota titulo="Enviadas" ao_lado={<LinkTexto href="/notas" texto="PDF e XML dos fretes emitidos" />}>
          {/* No lugar do remetente, quem emite (o TAC); embaixo, o passo do preparo. */}
          {itens?.map((n) => (
            <LinhaNota key={n.name} nota={{ ...n, remetente: `TAC ${documento(n.tac_documento)}` }} obs={n.preparo_motivo ? `Devolvida: ${n.preparo_motivo}` : n.preparo} />
          ))}
        </CartoesDeNota>
        {itens === null && !erro ? <Carregando oque="Buscando as Notas preparadas"><OssoNotas n={3} /></Carregando> : null}
        {itens?.length === 0 ? <Placa><Texto apoio>Nenhuma Nota preparada ainda.</Texto></Placa> : null}
      </View>
    </Tela>
  );
}
