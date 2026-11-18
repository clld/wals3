from sqlalchemy import TIMESTAMP, cast
from sqlalchemy.orm import joinedload
from pyramid.view import view_config
from pyramid.httpexceptions import HTTPFound, HTTPNotFound

from clld.db.meta import DBSession
from clld.db.models.common import Source, Language, LanguageIdentifier, Identifier, Config
from clld.db.util import icontains
from clld.web.views.olac import OlacConfig, olac_with_cfg, Participant, Institution

from wals3.models import Family, Genus, Feature, WalsLanguage
from wals3.util import LanguoidSelect


@view_config(route_name='languoids', renderer='json')
def languoids(request):  # noqa: C901
    if request.params.get('id'):
        if '-' not in request.params['id']:
            return HTTPNotFound()
        m, id_ = request.params['id'].split('-', 1)
        model = dict(w=Language, g=Genus, f=Family).get(m)
        if not model:
            return HTTPNotFound()
        obj = model.get(id_, default=None)
        if not obj:
            return HTTPNotFound()
        return HTTPFound(location=request.resource_url(obj))

    max_results = 20
    qs = request.params.get('q')
    if not qs:
        return []

    query = DBSession.query(Language)\
        .filter(icontains(Language.name, qs))\
        .order_by(WalsLanguage.ascii_name).limit(max_results)

    res = [lg for lg in query]

    if len(res) < max_results:
        max_results = max_results - len(res)

        # fill up suggestions with matching alternative names:
        for lg in DBSession.query(Language)\
                .join(Language.languageidentifier)\
                .join(LanguageIdentifier.identifier)\
                .filter(icontains(Identifier.name, qs))\
                .order_by(WalsLanguage.ascii_name).limit(max_results):
            if lg not in res:
                res.append(lg)

    if len(res) < max_results:
        max_results = max_results - len(res)

        # fill up with matching genera:
        for lg in DBSession.query(Genus)\
                .filter(icontains(Genus.name, qs))\
                .order_by(Genus.name).limit(max_results):
            res.append(lg)

    if len(res) < max_results:
        max_results = max_results - len(res)

        # fill up with matching families:
        for lg in DBSession.query(Family)\
                .filter(icontains(Family.name, qs))\
                .order_by(Family.name).limit(max_results):
            res.append(lg)

    ms = LanguoidSelect(request, None, None, url='x')
    return dict(results=list(map(ms.format_result, res)), context={}, more=False)


@view_config(route_name='feature_info', renderer='json')
def info(request):
    feature = Feature.get(request.matchdict['id'])
    return {
        'name': feature.name,
        'values': [{'name': d.name, 'number': i + 1}
                   for i, d in enumerate(feature.domain)],
    }


@view_config(route_name='genealogy', renderer='genealogy.mako')
def genealogy(request):
    request.tm.abort()
    return dict(
        text=DBSession.query(Config).filter(Config.key=='genealogy').first().value,
        families=DBSession.query(Family).order_by(Family.id)
        .options(joinedload(Family.genera, Genus.languages)))


@view_config(route_name='sample', renderer='sample.mako')
def sample(ctx, _):
    return {'ctx': ctx}


@view_config(route_name='sample_alt', renderer='json')
def sample_alt(ctx, _):
    return ctx


class OlacConfigSource(OlacConfig):
    def _query(self, req):
        return req.db.query(Source)

    def get_earliest_record(self, req):
        return self._query(req).order_by(Source.updated, Source.pk).first()

    def get_record(self, req, identifier):
        rec = Source.get(self.parse_identifier(req, identifier), default=None)
        assert rec
        return rec

    def query_records(self, req, from_=None, until=None):
        q = self._query(req).order_by(Source.pk)
        if from_:
            q = q.filter(Source.updated >= cast(from_, TIMESTAMP(timezone=True)))
        if until:
            q = q.filter(Source.updated < cast(until, TIMESTAMP(timezone=True)))
        return q

    def format_identifier(self, req, item):
        return self.delimiter.join(
            [self.scheme, 'refdb.' + req.dataset.domain, str(item.pk)])

    def parse_identifier(self, req, id_):
        assert self.delimiter in id_
        return int(id_.split(self.delimiter)[-1])

    def description(self, req):
        return {
            'archiveURL': f'https://{req.dataset.domain}/refdb_oai',
            'participants': [
                Participant("Admin", 'Robert Forkel', 'robert_forkel@eva.mpg.de'),
            ] + [Participant("Editor",
                             ed.contributor.name,
                             ed.contributor.email or req.dataset.contact)
                 for ed in req.dataset.editors],
            'institution': Institution(
                req.dataset.publisher_name,
                req.dataset.publisher_url,
                f'{req.dataset.publisher_place}, Germany',
            ),
            'synopsis':
                'The World Atlas of Language Structures Online is a large database '
            'of structural (phonological, grammatical, lexical) properties of languages '
            'gathered from descriptive materials (such as reference grammars). The RefDB '
            'archive contains bibliographical records for all resources cited in WALS '
            'Online.',
        }


@view_config(route_name='olac.source')
def olac_source(req):
    return olac_with_cfg(req, OlacConfigSource())
