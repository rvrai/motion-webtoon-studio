import unittest
from learn_layout import fit,learned_camera,apply_feedback
class LayoutLearningTests(unittest.TestCase):
 def test_learned_repeated_action_corrects_camera_without_rewriting(self):
  samples=[{'event':'action','camera':'wide'},{'event':'action','camera':'wide'},{'event':'portrait','camera':'close'}]
  model=fit(samples);p=[{'beat':1,'scene':'bridge','camera':'close'}]
  q,changes=apply_feedback(model,[{'speaker':'narrator','text':'Mira and Tavi cross the bridge.'}],p)
  self.assertEqual(q,[{'beat':1,'scene':'bridge','camera':'wide'}]);self.assertEqual(len(changes),1)
  self.assertIsNone(learned_camera(model,'portrait')) # one example not enough evidence
if __name__=='__main__':unittest.main()
