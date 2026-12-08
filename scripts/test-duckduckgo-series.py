"""Offline regression checks for series attribution and stale-document guards."""
import struct
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from duckduckgo_series import classify, complete, decode_packet, summarize


def snapshot(query='orbital mechanics', count=10, origin=2, text='Search results'):
    return {'document': {'url':'http://localhost:8080/~/sj/session/frame/https%3A%2F%2Fduckduckgo.com%2F%3Fq%3D'+query.replace(' ','%2520'),
                         'time_origin':origin,'ready_state':'complete','text_length':len(text),'text':text,
                         'result_count':count,'navigation':{'responseEnd':1,'loadEventEnd':2}}}


class SeriesTests(unittest.TestCase):
    def test_stale_query_cannot_succeed(self):
        self.assertFalse(complete(snapshot('old query'), 'orbital mechanics',1))

    def test_stale_document_cannot_succeed(self):
        self.assertFalse(complete(snapshot(origin=1),'orbital mechanics',1))

    def test_blank_document_cannot_complete(self):
        item=snapshot(text='')
        self.assertFalse(complete(item,'orbital mechanics',1))
        item['document']['url']='about:blank'
        self.assertFalse(complete(item,'orbital mechanics',1))

    def test_loaded_results_succeed(self):
        self.assertEqual(classify(snapshot(),'orbital mechanics',1,[]),'SUCCESS')

    def test_finished_without_results_is_not_success(self):
        self.assertEqual(classify(snapshot(count=0),'orbital mechanics',1,[]),'COMPLETE_WITHOUT_RESULTS')

    def test_proxy_error_is_separate_from_destination_restriction(self):
        response={'url':'https://duckduckgo.com/?q=orbital%20mechanics','type':'document','status':403}
        self.assertEqual(classify(snapshot(count=0,text='Forbidden'),'orbital mechanics',1,[response]),'DESTINATION_HTTP_RESTRICTION')
        response['status']=502
        self.assertEqual(classify(snapshot(count=0,text='Internal Service Worker Error: fixture'),'orbital mechanics',1,[response]),'PROXY_ERROR_DOCUMENT')

    def test_initial_document_is_not_restriction_for_new_query(self):
        response={'url':'https://duckduckgo.com/?q=old','type':'document','status':403}
        self.assertEqual(classify(snapshot('old',count=0,text='Forbidden'),'orbital mechanics',1,[response]),'NAVIGATION_TIMEOUT')

    def test_linked_error_redirect_is_completed_destination_failure(self):
        item=snapshot(count=0,text='Unexpected error. Please try again.')
        url='https://duckduckgo.com/static-pages/home-error/418.html?bno=fixture'
        item['document']['url']=url
        responses=[{'url':'https://duckduckgo.com/?q=orbital%20mechanics','type':'document','status':302,'headers':{'location':url}},
                   {'url':url,'type':'document','status':200,'headers':{}}]
        self.assertTrue(complete(item,'orbital mechanics',1,responses))
        self.assertEqual(classify(item,'orbital mechanics',1,responses),'DESTINATION_ERROR_REDIRECT')
        self.assertEqual(classify(item,'orbital mechanics',2,responses),'NAVIGATION_TIMEOUT')
        self.assertEqual(classify(item,'orbital mechanics',1,[]),'NAVIGATION_TIMEOUT')
        prefix='http://localhost:8080/~/sj/session/frame/'
        encoded=prefix+'https%3A%2F%2Fduckduckgo.com%2Fstatic-pages%2Fhome-error%2F418.html%3Fbno%3Dfixture'
        item['document']['url']=encoded
        responses[0]['headers']['location']=encoded
        responses[1]['url']=encoded
        self.assertEqual(classify(item,'orbital mechanics',1,responses),'DESTINATION_ERROR_REDIRECT')

    def test_wisp_connect_and_close(self):
        connect=decode_packet(struct.pack('<BIBH',1,17,1,443)+b'duckduckgo.com')
        self.assertEqual((connect['type'],connect['stream_id'],connect['port'],connect['hostname']),('CONNECT',17,443,'duckduckgo.com'))
        closed=decode_packet(struct.pack('<BIB',4,17,0x48))
        self.assertEqual(closed['reason_name'],'HostBlocked')
        self.assertEqual(decode_packet(struct.pack('<BIB',4,17,2))['reason_name'],'Voluntary')

    def test_worker_initialization_failure_is_not_destination_timeout(self):
        item={'shell_status':'Proxy initialization failed: Service worker did not take control. Reload this page.',
              'document':{'url':'about:blank','text_length':0,'time_origin':2}}
        self.assertEqual(classify(item,'orbital mechanics',1,[]),'PROXY_INITIALIZATION_FAILURE')
        self.assertFalse(complete(item,'orbital mechanics',1))

    def test_skipped_attempts_are_not_counted_as_success_or_failure(self):
        result=summarize([{'browser':'firefox','deployment':'production','condition':'consecutive','outcome':'SUCCESS'},
                          {'browser':'firefox','deployment':'production','condition':'consecutive','outcome':'NAVIGATION_TIMEOUT'},
                          {'skipped':True}])['firefox/production']
        self.assertEqual((result['attempts'],result['successes'],result['success_rate']),(2,1,0.5))


if __name__=='__main__':
    unittest.main()
