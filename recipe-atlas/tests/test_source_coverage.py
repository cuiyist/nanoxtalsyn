"""Inventory paper totals count unique primary sources; home links to the inventory."""
import html
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from source_coverage import source_coverage, collection_metrics_html
from reader_collection import collection_summary
from catalog_view import render
from build_reader_views import library_body
from build_inventory import home_inventory_link
import build_inventory


def record(rid='record-a', doi='10.9999/paper-a', source='source-a'):
    return {'record_id':rid, 'collection':'reviewed_literature',
            'record_type':'literature_protocol', 'reader_role':'synthesis_route',
            'quality':{'review_status':'source_reviewed', 'requested_tasks':[]},
            'material':{'formula':'ZnO'}, 'operations':[{'stage':'synthesis'}],
            'lineage':{'source_group':source},
            'sources':[{'id':'supporting-citation', 'doi':'10.9999/not-primary'},
                       {'id':source, 'doi':doi}]}


class SourceCoverageTests(unittest.TestCase):
    def test_inventory_destination_receives_complete_collection_block(self):
        # Exercise the real output sink. The upstream inventory calculation is
        # stubbed; the separately supplied collection has distinguishable counts.
        summary=dict.fromkeys(('canonical_records','public_material_hubs','synthesis_route_variant_records',
            'formal_full_main_and_matched_si_reviews','formal_full_review_pages',
            'local_paper_groups_indexed','local_document_files_indexed','direct_synthesis_target_systems'),0)
        summary.update(full_corpus_recipe_count=None,full_corpus_distinct_synthesized_material_count=None)
        inventory=dict(summary=summary,per_paper=[],per_material=[],material_system_lists={'direct_synthesis_targets':[]})
        collection=dict(material_families=7,synthesis_structure_pairs=11,source_coverage={
            'reviewed_contributing_papers':2,'machine_extracted_contributing_papers':1,
            'total_contributing_papers':3,'audited_primary_dois':['fixture:a','fixture:b'],
            'source_extracted_primary_dois':['fixture:c']})
        with TemporaryDirectory() as tmp:
            root=Path(tmp);dist=root/'dist';data=dist/'data';data.mkdir(parents=True)
            for name,obj in [('materials-index',{'materials':[]}),('paper-review-index',{'papers':[]}),
                             ('library-index',{'papers':[],'summary':{'sourceDocumentCount':0}}),
                             ('reader-collection',collection)]:
                (data/(name+'.json')).write_text(json.dumps(obj),encoding='utf-8')
            (dist/'index.html').write_text('<div class="element-controls"></div>',encoding='utf-8')
            with patch.object(build_inventory,'ROOT',root),patch.object(build_inventory,'generate',return_value=inventory):
                build_inventory.main()
            block=collection_metrics_html(collection)
            self.assertEqual((dist/'inventory.html').read_text('utf-8').count(block),1)
            home=(dist/'index.html').read_text('utf-8')
            self.assertNotIn('data-paper-total',home)
            self.assertEqual(home.count('href="inventory.html"'),1)

    def test_home_replaces_old_cards_with_one_inventory_link(self):
        old='<!--inventory-summary-start-->Papers, materials and recipes<!--inventory-summary-end-->'
        home=home_inventory_link(old+'<div class="element-controls"></div>')
        self.assertEqual(home,home_inventory_link(home))
        self.assertEqual(home.count('href="inventory.html"'),1)
        self.assertIn('<section class="inventory-link" aria-label="Website source coverage and published collection">',home)
        self.assertNotIn('Papers, materials and recipes',home)
        self.assertNotIn('inventory-overview',home)
        with self.assertRaises(ValueError):home_inventory_link('<main></main>')

    def test_primary_source_only_many_variants_count_once(self):
        report = source_coverage([record('one'), record('two'), record('three')])
        self.assertEqual(1, report['total_contributing_papers'])
        self.assertEqual(1, report['reviewed_contributing_papers'])

    def test_distinct_primary_sources_use_casefolded_doi_url_or_id(self):
        first = record('one','10.9999/PAPER-A')
        second = record('two','10.9999/paper-a','different-lineage-same-paper')
        third = record('three',None,'source-b')
        third['sources'][1]['url'] = 'https://example.org/paper-c'
        fourth = record('four',None,'paper-d')
        fourth['sources'][1].pop('doi')
        report = source_coverage([first, second, third, fourth])
        self.assertEqual(3, report['total_contributing_papers'])

    def test_missing_primary_source_is_not_replaced_by_a_citation(self):
        broken = record(); broken['lineage']['source_group']='missing'
        with self.assertRaises(StopIteration):
            source_coverage([broken])

    def test_empty_regular_collection_is_zero(self):
        self.assertEqual(0, source_coverage([])['total_contributing_papers'])

    def test_machine_sources_cannot_inflate_audited_count(self):
        row=record();row['collection']='machine_extracted'
        with self.assertRaisesRegex(ValueError,'cannot contribute'):source_coverage([row])

    def test_collection_cards_explain_paper_level_count(self):
        collection = collection_summary([record()], [], [])
        page = collection_metrics_html(collection)
        self.assertIn('>1</strong><span>Papers</span>', page)
        self.assertNotIn('Audited + machine-extracted papers',page)
        self.assertIn('Source locators, individual source scopes and missing information', page)
        self.assertEqual(['10.9999/paper-a'],collection['source_coverage']['audited_primary_dois'])
        self.assertNotIn('preliminary', page.lower())
        self.assertIn('Each contributing primary paper counts once', page)

    def test_dataset_and_library_have_no_preliminary_lane(self):
        collection = collection_summary([record()], [], [])
        dataset = render({'reader_collection':collection}, {'records':[]},
                         lambda title:'<html><head></head>', lambda:'', html.escape, str)
        library = library_body(collection)
        for page in (dataset, library):
            self.assertNotIn('preliminary', page.lower())
            self.assertNotIn('Papers across all tiers', page)


if __name__ == '__main__':
    unittest.main()
